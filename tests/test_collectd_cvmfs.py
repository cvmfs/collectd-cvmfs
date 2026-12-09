import sys

import pytest
from unittest.mock import MagicMock, Mock, mock_open, patch

configure_data = [
    (["ams.cern.ch"], ["nioerr"], True, True, 30, 200),
    (["alice.cern.ch", "atlas.cern.ch", "cms.cern.cn"], ["ndownload", "nioerr", "usedfd"], False, False, 30, 200)
]

MOCK_METRICS_XATTR = 2
MOCK_METRICS_MOUNTTIME = 0.1
MOCK_METRICS_MEM_RSS = 1000
MOCK_METRICS_MEM_VMS = 2000


@pytest.fixture
def collectd_cvmfs():
    collectd = MagicMock()
    with patch.dict('sys.modules', {'collectd': collectd}):
        import collectd_cvmfs
        yield collectd_cvmfs


@pytest.fixture
def config():
    pass


def test_configure_defaults(collectd_cvmfs):
    with patch('collectd.register_read') as register_mock:
        probe_instance = collectd_cvmfs.CvmfsProbe()
        probe_instance.configure(Mock(children = []))

        collectd_cvmfs.collectd.register_read.assert_called_once

        args_sent = register_mock.call_args[1]
        probe_config = args_sent['data']
        assert probe_config.repos == []
        assert probe_config.attributes == []
        assert probe_config.memory == collectd_cvmfs.CONFIG_DEFAULT_MEMORY
        assert probe_config.mounttime == collectd_cvmfs.CONFIG_DEFAULT_MOUNTTIME
        assert probe_config.mounttimeout == collectd_cvmfs.CONFIG_DEFAULT_MOUNTTIMEOUT
        assert args_sent['name'] == probe_config.config_name
        assert args_sent['callback'] == probe_instance.read


@pytest.mark.parametrize("repos,attributes,memory,mounttime,mounttimeout,interval", configure_data)
def test_configure_single_ok(collectd_cvmfs, repos, attributes, memory, mounttime, mounttimeout, interval):
    # TODO: Simplify/fixturize the config init logic
    config = Mock()
    config.children = [
        Mock(key = 'Repo', values = repos),
        Mock(key = 'Attribute', values = attributes),
        Mock(key = 'Memory', values = [str(memory)]),
        Mock(key = 'MountTime', values = [str(mounttime)]),
        Mock(key = 'MountTimeout', values =[str(mounttimeout)]),
        Mock(key = 'Interval', values=[str(interval)])
    ]

    with patch('collectd.register_read') as register_mock:
        probe_instance = collectd_cvmfs.CvmfsProbe()
        probe_instance.configure(config)

        collectd_cvmfs.collectd.register_read.assert_called_once

        args_sent = register_mock.call_args[1]
        probe_config = args_sent['data']

        assert probe_config.repos == repos
        assert probe_config.attributes == attributes
        assert probe_config.memory == memory
        assert probe_config.mounttime == mounttime
        assert probe_config.mounttimeout == mounttimeout
        assert args_sent['name'] == probe_config.config_name
        assert args_sent['callback'] == probe_instance.read
        assert args_sent['interval'] == interval


@pytest.mark.parametrize("repos,attributes,memory,mounttime,mounttimeout,interval", configure_data)
def test_configure_multiple_ok(collectd_cvmfs, repos, attributes, memory, mounttime, mounttimeout, interval):
    # TODO: Simplify/fixturize the config init logic
    config = Mock()
    config.children = [Mock(key = 'Repo', values = [repo]) for repo in repos] + \
        [Mock(key = 'Attribute', values = [attr]) for attr in attributes] + \
        [Mock(key = 'Memory', values = [str(memory)]),
        Mock(key = 'MountTime', values = [str(mounttime)]),
        Mock(key = 'MountTimeout', values =[str(mounttimeout)]),
        Mock(key = 'Interval', values=[str(interval)])]

    with patch('collectd.register_read') as register_mock:
        probe_instance = collectd_cvmfs.CvmfsProbe()
        probe_instance.configure(config)

        collectd_cvmfs.collectd.register_read.assert_called_once

        args_sent = register_mock.call_args[1]
        probe_config = args_sent['data']

        assert probe_config.repos == repos
        assert probe_config.attributes == attributes
        assert probe_config.memory == memory
        assert probe_config.mounttime == mounttime
        assert args_sent['name'] == probe_config.config_name
        assert args_sent['callback'] == probe_instance.read
        assert args_sent['interval'] == interval


@pytest.mark.parametrize("strvalue,boolvalue", [("True", True), ("tRue", True), ("false", False), ("False", False)])
def test_str2bool_valid(collectd_cvmfs, strvalue, boolvalue):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    assert probe_instance.str2bool(strvalue) == boolvalue


@pytest.mark.parametrize("strvalue", [("Si"), ("On"), ("Off"), ("Noooo")])
def test_str2bool_invalid(collectd_cvmfs, strvalue):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    with pytest.raises(TypeError):
        probe_instance.str2bool(strvalue)


def test_read_empty(collectd_cvmfs):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_instance.configure(Mock(children = []))
    with patch('collectd.Values') as val_mock:
        probe_instance.read(collectd_cvmfs.CvmfsProbeConfig())
        val_mock.return_value.assert_not_called()


@pytest.mark.parametrize("repos,attributes,memory,mounttime, mounttimeout, interval", configure_data)
def test_read_ok(collectd_cvmfs, repos, attributes, memory, mounttime, mounttimeout, interval):
    # TODO: Simplify/fixturize the config init logic
    config = Mock()
    config.children = [
        Mock(key = 'Repo', values = repos),
        Mock(key = 'Attribute', values = attributes),
        Mock(key = 'Memory', values = [str(memory)]),
        Mock(key = 'MountTime', values = [str(mounttime)]),
        Mock(key = 'MountTimeout', values =[str(mounttimeout)]),
        Mock(key = 'Interval', values=[str(interval)])
    ]

    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_instance.configure(config)

    with patch('collectd.register_read') as register_mock:
        probe_instance.configure(config)
        probe_config = register_mock.call_args[1]['data']

        with patch('collectd_cvmfs.CvmfsProbe.read_mounttime', return_value=MOCK_METRICS_MOUNTTIME):
            with patch('xattr.getxattr', return_value=str(MOCK_METRICS_XATTR)):
                with patch('psutil.Process') as psutil_mock:
                    psutil_mock.return_value.get_memory_info.return_value = Mock(rss=MOCK_METRICS_MEM_RSS, vms=MOCK_METRICS_MEM_VMS)
                    with patch('collectd.Values') as val_mock:
                        probe_instance.read(probe_config)

                        collectd_cvmfs.collectd.Values.assert_called_once_with(plugin=collectd_cvmfs.PLUGIN_NAME)
                        if mounttime:
                            val_mock.return_value.dispatch.assert_any_call(type='mounttime', values=[MOCK_METRICS_MOUNTTIME], interval=probe_config.interval)
                            val_mock.return_value.dispatch.assert_any_call(type='mountok', values=[1], interval=probe_config.interval)
                        if memory:
                            psutil_mock.assert_any_call(MOCK_METRICS_XATTR)
                            val_mock.return_value.dispatch.assert_any_call(type='memory', type_instance='rss', values=[MOCK_METRICS_MEM_RSS], interval=probe_config.interval)
                            val_mock.return_value.dispatch.assert_any_call(type='memory', type_instance='vms', values=[MOCK_METRICS_MEM_VMS], interval=probe_config.interval)
                        for attr in attributes:
                            val_mock.return_value.dispatch.assert_any_call(type=attr, values=[MOCK_METRICS_XATTR], interval=probe_config.interval)


@pytest.mark.parametrize("repos,attributes,memory,mounttime,mounttimeout,interval", configure_data)
def test_read_mounttime_failed(collectd_cvmfs, repos, attributes, memory, mounttime, mounttimeout, interval):
    # TODO: Simplify/fixturize the config init logic
    config = Mock()
    config.children = [
        Mock(key = 'Repo', values = repos),
        Mock(key = 'Attribute', values = []),
        Mock(key = 'Memory', values = ["false"]),
        Mock(key = 'MountTime', values = [str(mounttime)]),
        Mock(key = 'MountTimeout', values =[str(mounttimeout)]),
        Mock(key = 'Interval', values=[str(interval)])
    ]

    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_instance.configure(config)

    with patch('collectd.register_read') as register_mock:
        probe_instance.configure(config)
        probe_config = register_mock.call_args[1]['data']

        with patch('collectd_cvmfs.CvmfsProbe.safe_scandir', side_effect=Exception('Catacroc!')):
            with patch('collectd.Values') as val_mock:
                probe_instance.read(probe_config)
                if mounttime:
                    val_mock.return_value.dispatch.assert_any_call(type='mountok', values=[0], interval=probe_config.interval)


MOCK_PROC_MOUNTS = (
    "proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0\n"
    "systemd-1 /cvmfs autofs rw,relatime,fd=29 0 0\n"
    "cvmfs2 /cvmfs/atlas.cern.ch fuse ro,nosuid,nodev,relatime,user_id=0,group_id=0,default_permissions,allow_other 0 0\n"
    "cvmfs2 /cvmfs/cms.cern.ch fuse ro,nosuid,nodev,relatime,user_id=0,group_id=0,default_permissions,allow_other 0 0\n"
    "/dev/sda1 /cvmfs/fake.cern.ch ext4 rw 0 0\n"
)


def _skipunmounted_config(collectd_cvmfs, repos, skipunmounted):
    config = Mock()
    config.children = [
        Mock(key = 'Repo', values = repos),
        Mock(key = 'Memory', values = ["false"]),
        Mock(key = 'MountTime', values = ["true"]),
        Mock(key = 'SkipUnmounted', values = [skipunmounted]),
    ]
    with patch('collectd.register_read') as register_mock:
        collectd_cvmfs.CvmfsProbe().configure(config)
        return register_mock.call_args[1]['data']


def test_configure_skipunmounted_default(collectd_cvmfs):
    assert collectd_cvmfs.CvmfsProbeConfig().skipunmounted is False


@pytest.mark.parametrize("strvalue,boolvalue", [("True", True), ("false", False)])
def test_configure_skipunmounted(collectd_cvmfs, strvalue, boolvalue):
    probe_config = _skipunmounted_config(collectd_cvmfs, [], strvalue)
    assert probe_config.skipunmounted == boolvalue


def test_mounted_repos(collectd_cvmfs):
    with patch('collectd_cvmfs.open', mock_open(read_data=MOCK_PROC_MOUNTS), create=True):
        mounted = collectd_cvmfs.CvmfsProbe().mounted_repos()
    assert mounted == {'/cvmfs/atlas.cern.ch', '/cvmfs/cms.cern.ch'}


def test_read_skipunmounted_true(collectd_cvmfs):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_config = _skipunmounted_config(
        collectd_cvmfs, ["atlas.cern.ch", "alice.cern.ch", "fake.cern.ch"], "true")

    with patch('collectd_cvmfs.open', mock_open(read_data=MOCK_PROC_MOUNTS), create=True):
        with patch('collectd_cvmfs.CvmfsProbe.read_mounttime', return_value=MOCK_METRICS_MOUNTTIME) as mt_mock:
            with patch('collectd.Values') as val_mock:
                probe_instance.read(probe_config)

    mt_mock.assert_called_once_with('/cvmfs/atlas.cern.ch', probe_config.mounttimeout)
    dispatch = val_mock.return_value.dispatch
    dispatch.assert_any_call(type='mountok', values=[1], interval=probe_config.interval)
    for call in dispatch.call_args_list:
        assert call[1].get('values') != [0]


def test_read_skipunmounted_false_probes_all(collectd_cvmfs):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_config = _skipunmounted_config(collectd_cvmfs, ["atlas.cern.ch", "alice.cern.ch"], "false")

    with patch('collectd_cvmfs.CvmfsProbe.mounted_repos') as mounted_mock:
        with patch('collectd_cvmfs.CvmfsProbe.read_mounttime', return_value=MOCK_METRICS_MOUNTTIME) as mt_mock:
            with patch('collectd.Values'):
                probe_instance.read(probe_config)

    mounted_mock.assert_not_called()
    assert mt_mock.call_count == 2


def test_read_skipunmounted_proc_mounts_unreadable(collectd_cvmfs):
    probe_instance = collectd_cvmfs.CvmfsProbe()
    probe_config = _skipunmounted_config(collectd_cvmfs, ["atlas.cern.ch"], "true")

    with patch('collectd_cvmfs.CvmfsProbe.mounted_repos', side_effect=IOError('nope')):
        with patch('collectd_cvmfs.CvmfsProbe.read_mounttime') as mt_mock:
            with patch('collectd.Values') as val_mock:
                probe_instance.read(probe_config)

    mt_mock.assert_not_called()
    val_mock.return_value.dispatch.assert_not_called()
