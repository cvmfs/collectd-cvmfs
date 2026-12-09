import collectd
import functools
import xattr
import os
import psutil
import threading
import time
import uuid

try:
    from os import scandir
except ImportError:
    from scandir import scandir

CVMFS_ROOT = '/cvmfs'
PROC_MOUNTS = '/proc/self/mounts'
CVMFS_MOUNT_SOURCE = 'cvmfs2'
PLUGIN_NAME = 'cvmfs'

CONFIG_DEFAULT_MEMORY = True
CONFIG_DEFAULT_MOUNTTIME = True
CONFIG_DEFAULT_INTERVAL = -1
CONFIG_DEFAULT_MOUNTTIMEOUT = 5
CONFIG_DEFAULT_SKIPUNMOUNTED = False

class CvmfsProbeConfig(object):
    def __init__(self):
        self.repos = []
        self.attributes = []
        self.memory = CONFIG_DEFAULT_MEMORY
        self.mounttime = CONFIG_DEFAULT_MOUNTTIME
        self.mounttimeout = CONFIG_DEFAULT_MOUNTTIMEOUT
        self.interval = CONFIG_DEFAULT_INTERVAL
        self.config_name = uuid.uuid4().hex
        self.skipunmounted = CONFIG_DEFAULT_SKIPUNMOUNTED
        self.verbose = False

    def __str__(self):
        return "CvmfsProbeConfig - Repos: {0} - Attributes: {1} - Memory: {2} - MountTime: {3} - Interval: {4} - ConfigName: {5} - Verbose: {6} - SkipUnmounted: {7}".format(
            self.repos,
            self.attributes,
            self.memory,
            self.mounttime,
            "%ss" % self.interval if self.interval > 0 else "global interval",
            self.config_name,
            self.verbose,
            self.skipunmounted
        )


class RepoProbeResult(object):
    """Everything read from a repository mountpoint during one probe."""
    def __init__(self):
        self.mounttime = None
        self.pid = None         # int, or the exception raised reading it
        self.attributes = {}    # name -> float, or the exception raised reading it


class CvmfsProbe(object):
    def __init__(self):
        # The thread currently probing each mountpoint. All filesystem access
        # to a mountpoint happens in such a thread, never in collectd's read
        # thread: on a hung mount the access blocks in the kernel, cannot be
        # interrupted or killed, and may never return. Starting at most one
        # thread per mountpoint bounds the damage to one stuck thread per repo.
        self._probe_threads = {}
        self._probe_lock = threading.Lock()

    def debug(self, msg, verbose=False):
        if verbose:
            collectd.info('{0} plugin: {1}'.format(PLUGIN_NAME, msg))


    def run_guarded(self, key, func, timeout):
        """Run func() in a thread and return its result, waiting at most timeout seconds.

        Raises if func() raised, if it did not finish in time, or if the
        previous call with the same key has still not finished.
        """
        outcome = {}

        def target():
            try:
                outcome['result'] = func()
            except Exception as e:
                outcome['error'] = e

        with self._probe_lock:
            previous = self._probe_threads.get(key)
            if previous is not None and previous.is_alive():
                raise Exception("Previous probe of {0} is still hung, not starting another".format(key))
            t = threading.Thread(target=target, name="cvmfs-probe {0}".format(key))
            t.daemon = True
            self._probe_threads[key] = t
            t.start()
        t.join(timeout)
        if t.is_alive():
            raise Exception("Probe timed out after {0} seconds".format(timeout))
        if 'error' in outcome:
            raise outcome['error']
        return outcome['result']


    def mounted_repos(self):
        """Return the set of mountpoints of cvmfs repositories currently mounted.

        Reads the kernel mount table rather than touching the mountpoints,
        so autofs is never triggered.
        """
        mountpoints = set()
        with open(PROC_MOUNTS) as f:
            for line in f:
                fields = line.split()
                if len(fields) >= 2 and fields[0] == CVMFS_MOUNT_SOURCE:
                    mountpoints.add(fields[1])
        return mountpoints


    def probe_mountpoint(self, repo_mountpoint, want_pid, attributes):
        """Read everything needed from the mountpoint. May block forever on a hung mount:
        only call through run_guarded."""
        result = RepoProbeResult()

        start = time.time()
        list(scandir(repo_mountpoint))
        result.mounttime = time.time() - start
        # Did we really mount it ?
        try:
            xattr.getxattr(repo_mountpoint, 'user.fqrn')
        except Exception:
            raise Exception("Repository was not mounted correctly")

        if want_pid:
            try:
                result.pid = int(xattr.getxattr(repo_mountpoint, 'user.pid'))
            except Exception as e:
                result.pid = e

        for attribute in attributes:
            try:
                result.attributes[attribute] = float(xattr.getxattr(repo_mountpoint, "user.%s" % attribute))
            except Exception as e:
                result.attributes[attribute] = e

        return result


    def read_memory(self, repo_pid):
        if isinstance(repo_pid, Exception):
            raise repo_pid
        process = psutil.Process(repo_pid)
        if callable(getattr(process, "get_memory_info", None)):
            return process.get_memory_info()
        else:
            return process.memory_info()

    def read(self, config):
        self.debug("probing config: {0}".format((config)), config.verbose)
        val = collectd.Values(plugin=PLUGIN_NAME)

        mounted = None
        if config.skipunmounted:
            try:
                mounted = self.mounted_repos()
            except Exception as e:
                collectd.warning('cvmfs: failed to read %s, skipping all repos: %s' % (PROC_MOUNTS, e))
                return

        for repo in config.repos:
            val.plugin_instance = repo
            val.interval = config.interval
            repo_mountpoint = os.path.join(CVMFS_ROOT, repo)

            if mounted is not None and repo_mountpoint not in mounted:
                self.debug("repo {0} not mounted, skipping".format(repo), config.verbose)
                continue

            try:
                probed = self.run_guarded(
                    repo_mountpoint,
                    functools.partial(self.probe_mountpoint, repo_mountpoint, config.memory, list(config.attributes)),
                    config.mounttimeout)
                if config.mounttime:
                    val.dispatch(type='mounttime', values=[probed.mounttime], interval=config.interval)
                    val.dispatch(type='mountok', values=[1], interval=config.interval)
            except Exception as e:
                collectd.warning('cvmfs: failed to get MountTime for repo %s: %s' % (repo, e))
                val.dispatch(type='mountok', values=[0], interval=config.interval)
                continue

            if config.memory:
                try:
                    repo_mem = self.read_memory(probed.pid)
                    val.dispatch(type='memory', type_instance='rss', values=[repo_mem.rss], interval=config.interval)
                    val.dispatch(type='memory', type_instance='vms', values=[repo_mem.vms], interval=config.interval)
                except Exception:
                    collectd.warning('cvmfs: failed to get Memory for repo %s' % repo)
                    val.dispatch(type='memory', type_instance='rss', values=[0], interval=config.interval)
                    val.dispatch(type='memory', type_instance='vms', values=[0], interval=config.interval)
                    continue

            for attribute in config.attributes:
                value = probed.attributes[attribute]
                if isinstance(value, Exception):
                    collectd.warning('cvmfs: failed to inspect attribute "user.%s" in  repo "%s"' % (attribute, repo_mountpoint))
                else:
                    val.dispatch(type=attribute, values=[value], interval=config.interval)


    def str2bool(self, boolstr):
        if boolstr.lower() == 'true':
            return True
        elif boolstr.lower() == 'false':
            return False
        else:
            raise TypeError('Boolean value expected.')


    def configure(self, conf):
        config = CvmfsProbeConfig()
        for node in conf.children:
            key = node.key.lower()
            if key == 'repo':
                config.repos += node.values
            elif key == 'attribute':
                config.attributes += node.values
            elif key == 'memory':
                try:
                    config.memory = self.str2bool(node.values[0])
                except:
                    collectd.info("cvmfs: Memory value %s is not valid. It must be either True or False" % (node.values[0]))
            elif key == 'mounttime':
                try:
                    config.mounttime = self.str2bool(node.values[0])
                except:
                    collectd.info("cvmfs: MountTime value %s is not valid. It must be either True or False" % (node.values[0]))
            elif key == 'mounttimeout':
                config.mounttimeout = int(node.values[0])
            elif key == 'interval':
                config.interval = int(node.values[0])
            elif key == 'skipunmounted':
                try:
                    config.skipunmounted = self.str2bool(node.values[0])
                except:
                    collectd.info("cvmfs: SkipUnmounted value %s is not valid. It must be either True or False" % (node.values[0]))
            elif key == 'verbose':
                config.verbose = self.str2bool(node.values[0])

        if config.interval > 0:
            collectd.register_read(callback=self.read, data=config, interval=config.interval, name=config.config_name)
        else:
            collectd.register_read(callback=self.read, data=config, name=config.config_name)

        collectd.info("cvmfs: configured callback with config: {0}".format(config))

probe = CvmfsProbe()
collectd.register_config(probe.configure)
