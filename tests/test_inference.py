"""Tests for the inference adapter layer, config, and process manager."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from conftest import wait_until
from hf_model_manager.config import Settings, SettingsStore, sanitize_engine_paths
from hf_model_manager.core.inference import (
    ACTIVE_STATUSES, EVENT_INFERENCE, EngineAdapter, EngineMode, InferenceError,
    InferenceManager, LaunchPlan, RunSnapshot, RunSpec, default_engine_id, engine_ids,
    find_mmproj_candidates, get_engine, is_mmproj_file, match_mmproj,
    group_runs,
    numbered_output_path, parse_devices, register_engine, split_tts_prompts, unregister_engine,
)
from hf_model_manager.core.inference import manager as manager_module
from hf_model_manager.core.inference.llama_cpp import LlamaCppAdapter, split_extra_args
from hf_model_manager.core.inference.llama_cpp import (
    parse_service_address, parse_service_pid, parse_service_socket, parse_service_status,
)


def _exe(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / 'bin'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name + ('.exe' if os.name == 'nt' else ''))
    path.write_text('fake', encoding='utf-8')
    return path


def _model(tmp_path: Path, name: str = 'demo-q4.gguf') -> Path:
    folder = tmp_path / 'models' / 'org' / 'demo'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b'GGUF' + b'\x00' * 64)
    return path


def test_llama_cpp_modes_and_registry():
    adapter = get_engine('llama.cpp')
    assert isinstance(adapter, LlamaCppAdapter)
    assert [m.id for m in adapter.modes()] == ['server', 'tts']
    assert [m.title for m in adapter.modes()] == ['llama serve', 'llama-tts']
    server_mode = adapter.modes()[0]
    assert server_mode.executable_name == 'llama'
    assert server_mode.executable_label_key == 'engine.executable.llama'
    assert default_engine_id() == 'llama.cpp'
    assert 'llama.cpp' in engine_ids()
    with pytest.raises(InferenceError):
        get_engine('missing-engine')


def test_engine_registry_accepts_extensions_and_manager_is_engine_agnostic(tmp_path):
    class DummyAdapter(EngineAdapter):
        id = 'dummy'
        name = 'Dummy engine'

        def modes(self):
            return (EngineMode('run', 'dummy-run', 'engine.mode.server'),)

        def resolve_executable(self, settings, mode_id, app_dir=None):
            return '/bin/dummy'

        def prepare(self, spec, settings, app_dir=None):
            return LaunchPlan(argv=('/bin/dummy', spec.model_path), cwd='/', port=7654)

    register_engine(DummyAdapter())
    store = SettingsStore(tmp_path / 'settings.json')
    store.update(inference_engine='dummy')
    manager = InferenceManager(store=store, log_dir=tmp_path / 'logs')
    try:
        assert 'dummy' in engine_ids()
        adapter, plan = manager.prepare(RunSpec(model_id='m', model_name='m', model_path='whatever'))
        assert adapter.id == 'dummy'
        assert plan.argv == ('/bin/dummy', 'whatever')
    finally:
        manager.shutdown(timeout=1.0)
        unregister_engine('dummy')
    with pytest.raises(InferenceError):
        get_engine('dummy')


def test_llama_cpp_prepare_server_argv(tmp_path):
    exe = _exe(tmp_path, 'llama')
    model = _model(tmp_path)
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    adapter = LlamaCppAdapter()
    plan = adapter.prepare(
        RunSpec(
            model_id='org/demo', model_name='demo', model_path=str(model),
            ngl=12, ctx_size=2048, threads=8, host='0.0.0.0', port=9123,
            extra_args='--verbose --alias "my model"',
        ),
        settings, app_dir=tmp_path,
    )
    assert plan.argv == (
        str(exe.resolve()), 'serve', '-m', str(model.resolve()),
        '--host', '0.0.0.0', '--port', '9123', '-c', '2048', '-ngl', '12',
        '-t', '8', '--verbose', '--alias', 'my model',
    )
    assert plan.cwd == str(exe.resolve().parent)
    assert plan.host == '0.0.0.0' and plan.port == 9123
    assert plan.output_path == ''

    default_plan = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model), threads=0),
        settings, app_dir=tmp_path,
    )
    assert '-t' not in default_plan.argv
    assert ['--host', '127.0.0.1', '--port', '8080', '-c', '4096', '-ngl', '99'] == list(
        default_plan.argv[default_plan.argv.index('--host'):]
    )


def test_llama_cpp_prepare_tts_argv_and_validation(tmp_path):
    exe = _exe(tmp_path, 'llama-tts')
    model = _model(tmp_path)
    speaker = tmp_path / 'voice.wav'
    speaker.write_bytes(b'RIFF')
    settings = Settings(engine_paths={'llama.cpp': {'tts': str(exe)}})
    adapter = LlamaCppAdapter()
    plan = adapter.prepare(
        RunSpec(
            model_id='org/demo', model_name='demo', model_path=str(model), mode='tts',
            prompt='  hello world  ', output_path='audio/voice.wav', ngl=0, threads=4,
            speaker_file=str(speaker), extra_args='--seed 7',
        ),
        settings, app_dir=tmp_path,
    )
    output = (model.parent / 'audio' / 'voice.wav').resolve()
    assert plan.argv == (
        str(exe.resolve()), '-m', str(model.resolve()), '-p', 'hello world',
        '--output', str(output), '-ngl', '0', '-t', '4',
        '--tts-speaker-file', str(speaker.resolve()), '--seed', '7',
    )
    assert plan.output_path == str(output)
    assert plan.port is None and plan.host == ''
    assert output.parent.is_dir()

    base = dict(model_id='org/demo', model_name='demo', model_path=str(model), mode='tts', output_path='out.wav')
    with pytest.raises(InferenceError, match='synthesize'):
        adapter.prepare(RunSpec(**base, prompt='   '), settings, app_dir=tmp_path)
    with pytest.raises(InferenceError, match='Output audio'):
        adapter.prepare(RunSpec(**{**base, 'output_path': ''}, prompt='hi'), settings, app_dir=tmp_path)
    with pytest.raises(InferenceError, match='Speaker reference'):
        adapter.prepare(RunSpec(**base, prompt='hi', speaker_file=str(tmp_path / 'none.wav')), settings, app_dir=tmp_path)
    with pytest.raises(InferenceError, match='Model file not found'):
        adapter.prepare(RunSpec(**{**base, 'model_path': str(tmp_path / 'missing.gguf')}, prompt='hi'), settings, app_dir=tmp_path)
    with pytest.raises(InferenceError, match='Output path is a directory'):
        adapter.prepare(RunSpec(**{**base, 'output_path': str(tmp_path)}, prompt='hi'), settings, app_dir=tmp_path)


def test_parse_devices_extracts_ids_and_labels():
    output = (
        'ggml_cuda_init: found 1 CUDA devices:\n'
        '  Device 0: NVIDIA GeForce RTX 4090, compute capability 8.9, VMM: yes\n'
        'Available devices:\n'
        '  CUDA0: NVIDIA GeForce RTX 4090 (24564 MiB, 24120 MiB free)\n'
        '  CPU: AMD Ryzen 9 7950X (32 KiB, 32 KiB free)\n'
        '  CUDA0: duplicate line\n'
    )
    assert parse_devices(output) == [
        ('CUDA0', 'CUDA0: NVIDIA GeForce RTX 4090 (24564 MiB, 24120 MiB free)'),
        ('CPU', 'CPU: AMD Ryzen 9 7950X (32 KiB, 32 KiB free)'),
    ]
    assert parse_devices('no device header here') == []
    assert parse_devices(
        'Available devices:\r\n\x1b[32m  Vulkan0: AMD Radeon\x1b[0m\r\n'
        '  ggml_backend_init: log line\r\n'
    ) == [('Vulkan0', 'Vulkan0: AMD Radeon')]


def test_llama_cpp_list_devices_runs_sibling_llama_cli(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    cli = _exe(tmp_path, 'llama-cli')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    calls = {}

    class Completed:
        returncode = 0
        stdout = 'Available devices:\n  CUDA0: Test GPU (8192 MiB free)\n  CPU: Test CPU\n'

    def fake_run(argv, **kwargs):
        calls['argv'] = argv
        calls['kwargs'] = kwargs
        return Completed()

    monkeypatch.setattr('hf_model_manager.core.inference.llama_cpp.subprocess.run', fake_run)
    devices = LlamaCppAdapter().list_devices(settings, app_dir=tmp_path)
    assert devices == [
        ('CUDA0', 'CUDA0: Test GPU (8192 MiB free)'),
        ('CPU', 'CPU: Test CPU'),
    ]
    assert calls['argv'] == [str(cli.resolve()), '--list-devices']
    assert calls['kwargs']['cwd'] == str(exe.resolve().parent)
    assert calls['kwargs']['stdin'] is subprocess.DEVNULL
    assert calls['kwargs']['stderr'] is subprocess.STDOUT
    assert calls['kwargs']['timeout'] == 8.0
    if os.name == 'nt':
        assert calls['kwargs']['creationflags'] & subprocess.CREATE_NO_WINDOW


def test_llama_cpp_list_devices_reports_missing_cli_and_failures(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    adapter = LlamaCppAdapter()
    with pytest.raises(InferenceError, match='llama-cli executable not found'):
        adapter.list_devices(settings, app_dir=tmp_path)

    _exe(tmp_path, 'llama-cli')

    class Failed:
        returncode = 3
        stdout = 'first line\nFATAL: backend init failed\n'

    monkeypatch.setattr(
        'hf_model_manager.core.inference.llama_cpp.subprocess.run',
        lambda argv, **kwargs: Failed(),
    )
    with pytest.raises(InferenceError, match=r'exit 3.*FATAL: backend init failed'):
        adapter.list_devices(settings, app_dir=tmp_path)

    def raise_timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get('timeout', 0))

    monkeypatch.setattr('hf_model_manager.core.inference.llama_cpp.subprocess.run', raise_timeout)
    with pytest.raises(InferenceError, match='Timed out'):
        adapter.list_devices(settings, app_dir=tmp_path)


def test_llama_cpp_prepare_passes_device_only_when_selected(tmp_path):
    server = _exe(tmp_path, 'llama')
    tts = _exe(tmp_path, 'llama-tts')
    model = _model(tmp_path)
    settings = Settings(engine_paths={'llama.cpp': {'server': str(server), 'tts': str(tts)}})
    adapter = LlamaCppAdapter()
    base = dict(model_id='org/demo', model_name='demo', model_path=str(model))

    server_plan = adapter.prepare(RunSpec(**base, mode='server', device='  CUDA0  '), settings, app_dir=tmp_path)
    idx = list(server_plan.argv).index('--device')
    assert list(server_plan.argv[idx:idx + 2]) == ['--device', 'CUDA0']
    assert list(server_plan.argv).index('--device') < list(server_plan.argv).index('--host')

    tts_plan = adapter.prepare(
        RunSpec(**base, mode='tts', device='CPU', prompt='hi', output_path='out.wav'),
        settings, app_dir=tmp_path,
    )
    idx = list(tts_plan.argv).index('--device')
    assert list(tts_plan.argv[idx:idx + 2]) == ['--device', 'CPU']
    assert list(tts_plan.argv).index('--device') < list(tts_plan.argv).index('-p')

    none_server = adapter.prepare(RunSpec(**base, mode='server', device='   '), settings, app_dir=tmp_path)
    assert '--device' not in none_server.argv
    none_tts = adapter.prepare(
        RunSpec(**base, mode='tts', prompt='hi', output_path='out.wav'), settings, app_dir=tmp_path,
    )
    assert '--device' not in none_tts.argv
    with pytest.raises(InferenceError, match='Invalid device'):
        adapter.prepare(RunSpec(**base, device='CUDA0 --host x'), settings, app_dir=tmp_path)
    with pytest.raises(InferenceError, match='Invalid device'):
        adapter.prepare(RunSpec(**base, device='--verbose'), settings, app_dir=tmp_path)

    cpu_server = adapter.prepare(
        RunSpec(**base, mode='server', device='none', ngl=42), settings, app_dir=tmp_path,
    )
    idx = list(cpu_server.argv).index('--device')
    assert list(cpu_server.argv[idx:idx + 2]) == ['--device', 'none']
    ngl_idx = list(cpu_server.argv).index('-ngl')
    assert list(cpu_server.argv[ngl_idx:ngl_idx + 2]) == ['-ngl', '0']
    cpu_tts = adapter.prepare(
        RunSpec(**base, mode='tts', device='none', ngl=42, prompt='hi', output_path='out.wav'),
        settings, app_dir=tmp_path,
    )
    idx = list(cpu_tts.argv).index('--device')
    assert list(cpu_tts.argv[idx:idx + 2]) == ['--device', 'none']
    ngl_idx = list(cpu_tts.argv).index('-ngl')
    assert list(cpu_tts.argv[ngl_idx:ngl_idx + 2]) == ['-ngl', '0']


def test_llama_cpp_resolve_executable_from_file_folder_and_app_dir(tmp_path, monkeypatch):
    adapter = LlamaCppAdapter()
    server = _exe(tmp_path, 'llama')
    tts = _exe(tmp_path, 'llama-tts')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(server), 'tts': str(server.parent)}})
    assert adapter.resolve_executable(settings, 'server', app_dir=tmp_path) == str(server.resolve())
    assert adapter.resolve_executable(settings, 'tts', app_dir=tmp_path) == str(tts.resolve())
    with pytest.raises(InferenceError, match='Unsupported llama.cpp mode'):
        adapter.resolve_executable(settings, 'stream', app_dir=tmp_path)
    bad_folder = tmp_path / 'empty-bin'
    bad_folder.mkdir()
    bad = Settings(engine_paths={'llama.cpp': {'server': str(bad_folder), 'tts': str(tmp_path / 'nope')}})
    with pytest.raises(InferenceError, match='not found'):
        adapter.resolve_executable(bad, 'server', app_dir=tmp_path)
    with pytest.raises(InferenceError, match='not found'):
        adapter.resolve_executable(bad, 'tts', app_dir=tmp_path)

    legacy_folder = tmp_path / 'legacy-bin'
    legacy_folder.mkdir()
    legacy = legacy_folder / ('llama-server.exe' if os.name == 'nt' else 'llama-server')
    legacy.write_text('fake', encoding='utf-8')
    with pytest.raises(InferenceError, match='not found'):
        adapter.resolve_executable(
            Settings(engine_paths={'llama.cpp': {'server': str(legacy_folder)}}),
            'server', app_dir=tmp_path,
        )

    app_dir = tmp_path / 'app'
    app_dir.mkdir()
    (app_dir / ('llama-server.exe' if os.name == 'nt' else 'llama-server')).write_text(
        'legacy', encoding='utf-8',
    )
    app_exe = app_dir / ('llama.exe' if os.name == 'nt' else 'llama')
    app_exe.write_text('fake', encoding='utf-8')
    monkeypatch.setattr('shutil.which', lambda name: None)
    assert adapter.resolve_executable(Settings(), 'server', app_dir=app_dir) == str(app_exe.resolve())
    with pytest.raises(InferenceError, match='not found'):
        adapter.resolve_executable(Settings(), 'tts', app_dir=app_dir)
    # unknown engines/modes and invalid numeric parameters surface as InferenceError
    with pytest.raises(InferenceError):
        adapter.prepare(RunSpec(model_id='m', model_name='m', model_path=str(_model(tmp_path)), port=0),
                        Settings(engine_paths={'llama.cpp': {'server': str(server)}}), app_dir=tmp_path)
    with pytest.raises(InferenceError):
        adapter.prepare(RunSpec(model_id='m', model_name='m', model_path=str(_model(tmp_path)), ngl=-1),
                        Settings(engine_paths={'llama.cpp': {'server': str(server)}}), app_dir=tmp_path)


def test_split_extra_args_quotes():
    assert split_extra_args('') == []
    assert split_extra_args('--a 1 --b "two words"') == ['--a', '1', '--b', 'two words']
    with pytest.raises(InferenceError):
        split_extra_args('--a "unterminated')


def test_mmproj_file_detection_and_matching(tmp_path):
    assert is_mmproj_file('MMPROJ-F16.GGUF')
    assert is_mmproj_file('Qwen2.5-VL-mmproj-BF16.gguf')
    assert not is_mmproj_file('Qwen2.5-VL-Q4_K_M.gguf')
    assert not is_mmproj_file('mmproj-notes.txt')

    model = _model(tmp_path, 'Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf')
    folder = model.parent
    best = folder / 'mmproj-Qwen2.5-VL-7B-Instruct-F16.gguf'
    other = folder / 'mmproj-Other-8B-F16.gguf'
    best.write_bytes(b'GGUF')
    other.write_bytes(b'GGUF')
    (folder / 'mmproj-notes.txt').write_text('not a projector', encoding='utf-8')
    nested = folder / 'nested'
    nested.mkdir()
    (nested / 'mmproj-nested.gguf').write_bytes(b'GGUF')

    assert find_mmproj_candidates(model) == [best, other]
    assert match_mmproj(model) == best

    lone = _model(tmp_path / 'lone', 'demo-q4_k_m.gguf')
    projector = lone.parent / 'mmproj-demo-f16.gguf'
    projector.write_bytes(b'GGUF')
    assert match_mmproj(lone) == projector  # quantization tags do not prevent matching

    empty = _model(tmp_path / 'empty', 'plain.gguf')
    assert find_mmproj_candidates(empty) == [] and match_mmproj(empty) is None


def test_llama_cpp_prepare_mmproj_argument(tmp_path):
    exe = _exe(tmp_path, 'llama')
    model = _model(tmp_path)
    mmproj = model.parent / 'mmproj-F16.gguf'
    mmproj.write_bytes(b'GGUF')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    adapter = LlamaCppAdapter()

    plan = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model),
                mmproj_path=str(mmproj)),
        settings, app_dir=tmp_path,
    )
    assert plan.argv[:6] == (
        str(exe.resolve()), 'serve', '-m', str(model.resolve()), '--mmproj', str(mmproj.resolve()),
    )
    assert plan.argv[6:] == ('--host', '127.0.0.1', '--port', '8080', '-c', '4096', '-ngl', '99')

    # relative mmproj paths are anchored to the model file's folder
    relative = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model),
                mmproj_path='mmproj-F16.gguf'),
        settings, app_dir=tmp_path,
    )
    assert relative.argv[4:6] == ('--mmproj', str(mmproj.resolve()))

    plain = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model)),
        settings, app_dir=tmp_path,
    )
    assert '--mmproj' not in plain.argv
    blank = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model), mmproj_path='   '),
        settings, app_dir=tmp_path,
    )
    assert '--mmproj' not in blank.argv

    with pytest.raises(InferenceError, match='mmproj file not found'):
        adapter.prepare(
            RunSpec(model_id='org/demo', model_name='demo', model_path=str(model),
                    mmproj_path=str(tmp_path / 'missing-mmproj.gguf')),
            settings, app_dir=tmp_path,
        )

    tts_exe = _exe(tmp_path, 'llama-tts')
    tts_settings = Settings(engine_paths={'llama.cpp': {'tts': str(tts_exe)}})
    tts_plan = adapter.prepare(
        RunSpec(model_id='org/demo', model_name='demo', model_path=str(model), mode='tts',
                prompt='hello', output_path='voice.wav', mmproj_path=str(mmproj)),
        tts_settings, app_dir=tmp_path,
    )
    assert tts_plan.argv[:5] == (
        str(tts_exe.resolve()), '-m', str(model.resolve()), '--mmproj', str(mmproj.resolve()),
    )


def test_engine_paths_sanitized_and_persisted(tmp_path):
    assert sanitize_engine_paths({'llama.cpp': {'server': '  C:/tools/llama.exe  ', 'tts': '   '},
                                 'other': {'run': '/opt/engine'}, 'bad': 'not-a-dict', 'empty': {'x': 5}}) == {
        'llama.cpp': {'server': 'C:/tools/llama.exe'},
        'other': {'run': '/opt/engine'},
    }
    assert sanitize_engine_paths(None) == {}
    settings = Settings(inference_engine=' llama.cpp ', engine_paths={'llama.cpp': {'server': '  /x/llama '}}).sanitized()
    assert settings.inference_engine == 'llama.cpp'
    assert settings.engine_paths == {'llama.cpp': {'server': '/x/llama'}}

    path = tmp_path / 'settings.json'
    store = SettingsStore(path)
    store.save(settings)
    reloaded = SettingsStore(path).get()
    assert reloaded.inference_engine == 'llama.cpp'
    assert reloaded.engine_paths == {'llama.cpp': {'server': '/x/llama'}}
    updated = store.update(max_concurrent=2)
    assert updated.inference_engine == 'llama.cpp'
    assert updated.engine_paths == {'llama.cpp': {'server': '/x/llama'}}


def test_split_tts_prompts_normalizes_whitespace_and_newlines():
    assert split_tts_prompts('  first line  \r\n\r\n  second line \r third  ') == [
        'first line', 'second line', 'third',
    ]
    assert split_tts_prompts('\n\n  single  \n\n') == ['single']
    assert split_tts_prompts('a\n \n\n\tb\n\nc') == ['a', 'b', 'c']
    assert split_tts_prompts('  hello   world  ') == ['hello   world']
    assert split_tts_prompts('') == []
    assert split_tts_prompts('   \n \r\n\t') == []


def test_numbered_output_path_inserts_sequence_before_suffix(tmp_path):
    assert numbered_output_path('voice.wav', 1) == 'voice_1.wav'
    assert numbered_output_path('out/voice.wav', 12) == str(Path('out') / 'voice_12.wav')
    assert numbered_output_path(str(tmp_path / 'a.b.wav'), 3) == str(tmp_path / 'a.b_3.wav')
    assert numbered_output_path('voice', 2) == 'voice_2'
    with pytest.raises(InferenceError, match='Output audio'):
        numbered_output_path('   ', 1)

    # old settings files without engine fields still load with safe defaults
    old = tmp_path / 'old.json'
    old.write_text('{"endpoint": "https://x.test", "language": "en_US"}', encoding='utf-8')
    legacy = SettingsStore(old).get()
    assert legacy.inference_engine == '' and legacy.engine_paths == {}
    assert legacy.endpoint == 'https://x.test' and legacy.language == 'en_US'


class FakePopen:
    """A controllable subprocess stand-in for deterministic manager tests."""

    instances: list['FakePopen'] = []
    fail_with: Exception | None = None

    def __init__(self, argv, **kwargs):
        if FakePopen.fail_with is not None:
            raise FakePopen.fail_with
        self.argv = list(argv)
        self.kwargs = kwargs
        self.pid = 4242
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False
        self._done = threading.Event()
        self.stdout = kwargs.get('stdout')
        FakePopen.instances.append(self)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self._done.wait(timeout):
            raise subprocess.TimeoutExpired(self.argv, timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15
        self._done.set()

    def kill(self):
        self.killed = True
        self.returncode = -9
        self._done.set()

    def finish(self, code: int = 0) -> None:
        self.returncode = code
        handle = self.stdout
        if handle is not None:
            try:
                handle.write('FAKE ENGINE OUTPUT\n')
                handle.flush()
            except (OSError, ValueError):
                pass
        self._done.set()


@pytest.fixture
def inf_env(tmp_path, monkeypatch):
    FakePopen.instances = []
    FakePopen.fail_with = None
    monkeypatch.setattr(manager_module.subprocess, 'Popen', FakePopen)
    # Existing tests use FakePopen; keep the optional llama service probe off
    # unless a test opts into the service lifecycle explicitly.
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: None,
    )
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_address',
        lambda self, settings, app_dir=None: None,
    )
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: True,
    )
    exe = _exe(tmp_path, 'llama')
    tts = _exe(tmp_path, 'llama-tts')
    model = _model(tmp_path)
    store = SettingsStore(tmp_path / 'settings.json')
    store.save(Settings(engine_paths={'llama.cpp': {'server': str(exe), 'tts': str(tts)}}))
    events: list[tuple[str, tuple]] = []
    manager = InferenceManager(
        store=store,
        listener=lambda event, payload: events.append((event, payload)),
        log_dir=tmp_path / 'logs',
    )
    yield manager, store, events, model
    FakePopen.fail_with = None
    manager.shutdown(timeout=1.0)


def _spec(model: Path, **kwargs) -> RunSpec:
    values = dict(model_id='org/demo', model_name='Demo Model', model_path=str(model),
                  port=8123, ctx_size=1024, ngl=5)
    values.update(kwargs)
    return RunSpec(**values)


def test_manager_start_monitors_and_logs(inf_env):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model))
    assert run.status == 'running' and run.pid == 4242
    assert run.engine_id == 'llama.cpp' and run.engine_name == 'llama.cpp'
    assert run.host == '127.0.0.1' and run.port == 8123
    assert run.log_path and Path(run.log_path).is_file()
    assert Path(run.log_path).parent == Path(manager._log_dir)
    assert Path(run.log_path).name.startswith('inference_') and Path(run.log_path).suffix == '.log'
    assert manager.is_active('org/demo')
    assert manager.active_runs()[0].run_id == run.run_id
    assert manager.runs_for_model('org/demo')[0].run_id == run.run_id
    proc = FakePopen.instances[-1]
    assert proc.argv == list(run.argv)
    assert proc.kwargs['cwd'] == str(Path(run.executable).parent)
    assert proc.kwargs['stdin'] is subprocess.DEVNULL
    assert proc.kwargs['stderr'] == subprocess.STDOUT
    assert proc.kwargs['stdout'] is not None
    if os.name == 'nt':
        assert proc.kwargs['creationflags'] & subprocess.CREATE_NO_WINDOW
    assert events and events[0][0] == EVENT_INFERENCE and events[0][1][0].status == 'running'
    header = Path(run.log_path).read_text(encoding='utf-8')
    assert 'Demo Model' in header and 'llama.cpp' in header and str(model) in header
    assert '127.0.0.1:8123' in header and '-ngl' in header and '命令:' in header

    proc.finish(0)
    wait_until(lambda: manager.get(run.run_id).status == 'completed', timeout=3)
    done = manager.get(run.run_id)
    assert done.exit_code == 0 and done.finished_at > 0 and done.error == ''
    assert not manager.is_active('org/demo')
    wait_until(lambda: any(e[1][-1].status == 'completed' for e in events), timeout=3)
    wait_until(lambda: '进程已退出，退出码 0' in Path(run.log_path).read_text(encoding='utf-8'), timeout=3)
    text = Path(run.log_path).read_text(encoding='utf-8')
    assert 'FAKE ENGINE OUTPUT' in text


def test_manager_marks_nonzero_exit_as_failed(inf_env):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model))
    FakePopen.instances[-1].finish(3)
    wait_until(lambda: manager.get(run.run_id).status == 'failed', timeout=3)
    failed = manager.get(run.run_id)
    assert failed.exit_code == 3 and 'code 3' in failed.error
    assert manager.stop(run.run_id) is False


def test_manager_stop_and_stop_model(inf_env):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model))
    assert manager.stop(run.run_id) is True
    assert manager.get(run.run_id).status in ('stopping', 'stopped')
    proc = FakePopen.instances[-1]
    wait_until(lambda: manager.get(run.run_id).status == 'stopped', timeout=3)
    stopped = manager.get(run.run_id)
    assert proc.terminated and stopped.exit_code == -15 and stopped.error == ''
    assert manager.stop(run.run_id) is False
    assert any(e[1][-1].status == 'stopped' for e in events if e[1])

    run2 = manager.start(_spec(model, port=8124))
    assert manager.stop_model('org/demo') == 1
    wait_until(lambda: manager.get(run2.run_id).status == 'stopped', timeout=3)
    assert manager.stop_model('org/demo') == 0


def test_manager_port_conflict_and_free_port(inf_env):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model, port=8130))
    with pytest.raises(InferenceError, match='Port 8130 is already in use'):
        manager.start(_spec(model, model_id='org/other', model_name='Other', port=8130))
    assert len(FakePopen.instances) == 1
    assert manager.find_free_port(8130, '127.0.0.1', span=2) != 8130

    FakePopen.instances[-1].finish(0)
    wait_until(lambda: manager.get(run.run_id).status == 'completed', timeout=3)
    # the port is only reserved while a run is active
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    sock.listen(1)
    busy = sock.getsockname()[1]
    try:
        alternative = manager.find_free_port(busy, '127.0.0.1', span=3)
        assert alternative != busy and 1 <= alternative <= 65535
    finally:
        sock.close()
    run2 = manager.start(_spec(model, port=8130, model_id='org/other', model_name='Other'))
    assert run2.status == 'running'


def test_manager_logs_start_failure(inf_env):
    manager, store, events, model = inf_env
    FakePopen.fail_with = OSError('cannot launch')
    with pytest.raises(InferenceError, match='Failed to start llama.cpp'):
        manager.start(_spec(model))
    snaps = manager.snapshot()
    assert len(snaps) == 1 and snaps[0].status == 'failed' and snaps[0].pid == 0
    assert 'cannot launch' in snaps[0].error
    assert Path(snaps[0].log_path).is_file()
    assert '启动失败' in Path(snaps[0].log_path).read_text(encoding='utf-8')
    assert events and events[-1][1][-1].status == 'failed'
    FakePopen.fail_with = None
    manager.start(_spec(model))  # a later start still works


def test_manager_shutdown_stops_runs_and_rejects_new_work(inf_env):
    manager, store, events, model = inf_env
    first = manager.start(_spec(model, port=8140))
    second = manager.start(_spec(model, model_id='org/other', model_name='Other', port=8141))
    manager.shutdown(timeout=1.0)
    for run_id in (first.run_id, second.run_id):
        snap = manager.get(run_id)
        assert snap.status == 'stopped' and snap.exit_code == -15
    assert all(proc.terminated for proc in FakePopen.instances)
    with pytest.raises(InferenceError, match='shutting down'):
        manager.start(_spec(model, port=8142))


def test_manager_invalid_spec_writes_nothing(inf_env):
    manager, store, events, model = inf_env
    with pytest.raises(InferenceError, match='Unknown inference engine'):
        manager.start(_spec(model, engine_id='missing'))
    with pytest.raises(InferenceError, match='Port must be between 1 and 65535'):
        manager.start(_spec(model, port=70000))
    with pytest.raises(InferenceError, match='Output audio path is required'):
        manager.start(_spec(model, mode='tts', prompt='hello', output_path=''))
    assert manager.snapshot() == ()
    assert not FakePopen.instances
    assert not events
    log_dir = Path(manager._log_dir)
    assert not log_dir.exists() or not any(log_dir.iterdir())


def test_manager_tts_run_metadata(inf_env):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model, mode='tts', prompt='hi', output_path='voice.wav', port=8080))
    assert run.mode == 'tts' and run.port is None and run.host == ''
    assert run.output_path == str((model.parent / 'voice.wav').resolve())
    argv = list(run.argv)
    tts_exe = model.parents[3] / 'bin' / ('llama-tts.exe' if os.name == 'nt' else 'llama-tts')
    assert argv[0] == str(tts_exe.resolve())
    assert '--output' in argv and '--tts-speaker-file' not in argv
    header = Path(run.log_path).read_text(encoding='utf-8')
    assert '输出音频:' in header and 'voice.wav' in header


def test_manager_preserves_batch_metadata_in_snapshot_and_log(inf_env, tmp_path):
    manager, store, events, model = inf_env
    first = manager.start(_spec(
        model, mode='tts', prompt='one', output_path=str(tmp_path / 'voice_1.wav'),
        batch_id='batch-1', task_index=1, task_total=2,
    ))
    second = manager.start(_spec(
        model, mode='tts', prompt='two', output_path=str(tmp_path / 'voice_2.wav'),
        batch_id='batch-1', task_index=2, task_total=2,
    ))
    assert (first.batch_id, first.task_index, first.task_total) == ('batch-1', 1, 2)
    assert (second.batch_id, second.task_index, second.task_total) == ('batch-1', 2, 2)
    snapshots = manager.snapshot()
    assert [(s.batch_id, s.task_index, s.task_total) for s in snapshots] == [
        ('batch-1', 1, 2), ('batch-1', 2, 2),
    ]
    log_text = Path(first.log_path).read_text(encoding='utf-8')
    assert '任务: 1/2' in log_text
    assert '任务: 2/2' in Path(second.log_path).read_text(encoding='utf-8')
    groups = group_runs(snapshots)
    assert len(groups) == 1
    group = groups[0]
    assert group.is_batch and group.key == 'batch:batch-1'
    assert group.total == 2 and group.done == 0 and len(group.active) == 2
    assert group.status == 'running'


def test_group_runs_aggregates_batch_progress_and_keeps_singles():
    from dataclasses import replace

    base = RunSnapshot(
        run_id='r1', model_id='org/demo', model_name='Demo', model_path='demo.gguf',
        engine_id='llama.cpp', engine_name='llama.cpp', mode='tts', executable='llama-tts',
        argv=(), status='running', pid=1, created_at=1.0, log_path='a.log',
        output_path='voice_1.wav', batch_id='b1', task_index=1, task_total=3,
    )
    snapshots = (
        base,
        replace(base, run_id='r2', status='completed', created_at=2.0, task_index=2, output_path='voice_2.wav'),
        replace(base, run_id='r3', status='stopped', created_at=3.0, task_index=3, output_path='voice_3.wav'),
        replace(base, run_id='single', status='starting', created_at=4.0, batch_id='', task_index=0, task_total=0),
        replace(base, run_id='done-batch', status='completed', batch_id='b2', task_index=1, task_total=1),
    )
    groups = group_runs(snapshots)
    assert [g.key for g in groups] == ['batch:b1', 'single']
    batch = groups[0]
    assert batch.is_batch and batch.lead.run_id == 'r1'
    assert (batch.done, batch.total, len(batch.active), batch.status) == (2, 3, 1, 'running')
    single = groups[1]
    assert not single.is_batch and (single.done, single.total) == (0, 1)
    assert single.lead.run_id == 'single' and single.status == 'starting'
    stopping = (replace(base, run_id='s1', status='stopping', batch_id='b3', task_index=1, task_total=2),
                replace(base, run_id='s2', status='stopping', batch_id='b3', task_index=2, task_total=2))
    assert group_runs(stopping)[0].status == 'stopping'
    done = (replace(base, run_id='d1', status='completed'), replace(base, run_id='d2', status='failed'))
    assert group_runs(done) == ()
    assert group_runs(()) == ()

    queued = replace(base, run_id='q2', status='queued', task_index=2, created_at=5.0)
    queued_group = group_runs((base, queued))[0]
    assert queued_group.status == 'running' and queued_group.lead.run_id == 'r1'
    assert (queued_group.done, queued_group.total, queued_group.queued) == (0, 3, 1)
    only_queued = group_runs((replace(base, status='queued'), queued))[0]
    assert only_queued.status == 'queued' and only_queued.queued == 2


def _batch_specs(model: Path, tmp_path: Path, batch_id: str, count: int, **kwargs):
    return [
        _spec(
            model, mode='tts', prompt=f'line {index}',
            output_path=str(tmp_path / f'{batch_id}_{index}.wav'),
            batch_id=batch_id, task_index=index, task_total=count, **kwargs,
        )
        for index in range(1, count + 1)
    ]


def test_manager_parallel_queue_limits_tasks_and_creates_logs_on_launch(inf_env, tmp_path):
    manager, _store, events, model = inf_env
    specs = _batch_specs(model, tmp_path, 'q-parallel', 4)
    runs = manager.start_batch(specs, max_parallel=2)
    assert [run.status for run in runs] == ['running', 'running', 'queued', 'queued']
    assert [run.task_index for run in runs] == [1, 2, 3, 4]
    assert len(FakePopen.instances) == 2
    assert Path(runs[0].log_path).is_file() and Path(runs[1].log_path).is_file()
    assert runs[2].log_path == '' and runs[3].log_path == ''
    assert manager.is_active('org/demo') and len(manager.active_runs()) == 4
    group = group_runs(manager.snapshot())[0]
    assert (group.done, group.total, group.queued) == (0, 4, 2)
    assert group.lead.task_index == 1 and group.status == 'running'

    # Finishing one task frees exactly one slot and starts the next queued line.
    FakePopen.instances[0].finish(0)
    wait_until(lambda: manager.get(runs[2].run_id).status == 'running', timeout=3)
    snapshots = {run.task_index: run for run in manager.snapshot()}
    assert snapshots[1].status == 'completed'
    assert snapshots[2].status == 'running' and snapshots[3].status == 'running'
    assert snapshots[4].status == 'queued'
    assert len(FakePopen.instances) == 3
    assert snapshots[3].log_path and Path(snapshots[3].log_path).is_file()
    group = group_runs(manager.snapshot())[0]
    assert (group.done, group.total, group.queued) == (1, 4, 1)

    FakePopen.instances[1].finish(0)
    wait_until(lambda: manager.get(runs[3].run_id).status == 'running', timeout=3)
    assert len(FakePopen.instances) == 4
    FakePopen.instances[2].finish(0)
    FakePopen.instances[3].finish(0)
    wait_until(lambda: all(run.status == 'completed' for run in manager.snapshot()), timeout=3)
    assert group_runs(manager.snapshot()) == ()
    assert all(Path(run.log_path).is_file() for run in manager.snapshot())
    assert manager.active_runs() == ()
    wait_until(lambda: any(
        len(payload) == 4 and all(run.status == 'completed' for run in payload)
        for event, payload in events if event == EVENT_INFERENCE
    ), timeout=3)


def test_manager_cancels_queued_tasks_and_stops_batch(inf_env, tmp_path):
    manager, _store, _events, model = inf_env
    specs = _batch_specs(model, tmp_path, 'q-stop', 4)
    runs = manager.start_batch(specs, max_parallel=1)
    assert [run.status for run in runs] == ['running', 'queued', 'queued', 'queued']

    assert manager.stop(runs[2].run_id) is True
    assert manager.get(runs[2].run_id).status == 'cancelled'
    assert manager.stop(runs[2].run_id) is False
    assert manager.get(runs[0].run_id).status == 'running'
    assert group_runs(manager.snapshot())[0].queued == 2

    FakePopen.instances[0].finish(0)
    wait_until(lambda: manager.get(runs[1].run_id).status == 'running', timeout=3)
    assert len(FakePopen.instances) == 2  # cancelled task 3 is skipped
    assert manager.get(runs[3].run_id).status == 'queued'

    assert manager.stop_batch('q-stop') == 2
    assert manager.get(runs[1].run_id).status in ('stopping', 'stopped')
    assert manager.get(runs[3].run_id).status == 'cancelled'
    wait_until(lambda: manager.get(runs[1].run_id).status == 'stopped', timeout=3)
    assert FakePopen.instances[1].terminated and not FakePopen.instances[0].terminated
    assert len(FakePopen.instances) == 2
    assert manager.active_runs() == () and group_runs(manager.snapshot()) == ()

    second = manager.start_batch(_batch_specs(model, tmp_path, 'q-model', 3), max_parallel=1)
    assert manager.stop_model('org/demo') == 3
    assert manager.get(second[1].run_id).status == 'cancelled'
    assert manager.get(second[2].run_id).status == 'cancelled'
    wait_until(lambda: manager.get(second[0].run_id).status == 'stopped', timeout=3)
    assert len(FakePopen.instances) == 3
    assert manager.active_runs() == ()


def test_manager_shutdown_cancels_queued_tasks(inf_env, tmp_path):
    manager, _store, _events, model = inf_env
    specs = _batch_specs(model, tmp_path, 'q-shutdown', 3)
    runs = manager.start_batch(specs, max_parallel=1)
    manager.shutdown(timeout=1.0)
    for run in manager.snapshot():
        assert run.status in ('stopped', 'cancelled')
    assert manager.get(runs[0].run_id).status == 'stopped'
    assert manager.get(runs[1].run_id).status == 'cancelled'
    assert manager.get(runs[2].run_id).status == 'cancelled'
    assert len(FakePopen.instances) == 1


def test_parse_service_status_and_pid():
    assert parse_service_status('service is running (pid 1234)\n') is True
    assert parse_service_status('service is not running\n') is False
    assert parse_service_status("error: unknown command 'service'\n") is None
    assert parse_service_pid('service is running (pid 1234)\n') == 1234
    assert parse_service_pid('service is not running') is None


def test_parse_service_address():
    status = (
        'service is running (pid 1234)\n'
        '  address: http://127.0.0.1:8155\n'
        '  socket:  /tmp/llama-service.sock\n'
    )
    assert parse_service_address(status) == ('127.0.0.1', 8155)
    assert parse_service_address(status.replace('127.0.0.1', '[::1]')) == ('::1', 8155)
    assert parse_service_address('service is running (pid 1234)\n') is None
    assert parse_service_address('service is not running\n  address: http://127.0.0.1:8155\n') is None
    assert parse_service_address(status.replace(':8155', ':notaport')) is None


def test_llama_cpp_discovers_background_service_address(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    calls = []

    class Result:
        returncode = 0
        stdout = (
            'service is running (pid 987)\n'
            '  address: http://127.0.0.1:8155\n'
        )

    def fake_run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        return Result()

    monkeypatch.setattr('hf_model_manager.core.inference.llama_cpp.subprocess.run', fake_run)
    adapter = LlamaCppAdapter()
    assert adapter.background_service_address(settings, tmp_path) == ('127.0.0.1', 8155)
    assert calls[0][0] == [str(exe.resolve()), 'service', 'status']
    assert calls[0][1]['cwd'] == str(exe.resolve().parent)


def test_service_address_reuses_locked_host_instead_of_localhost_alias(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    sock = tmp_path / 'service dir' / 'service.sock'
    sock.parent.mkdir()
    (sock.parent / 'service.json').write_text(json.dumps({
        'pid': 987,
        'url': 'http://localhost:8155',
        'args': ['serve', '--host', '127.0.0.1', '--port', '8155'],
    }), encoding='utf-8')
    status = (
        'service is running (pid 987)\n'
        '  address: http://localhost:8155\n'
        f'  socket:  {sock}\n'
    )

    class Result:
        returncode = 0
        stdout = status

    monkeypatch.setattr(
        'hf_model_manager.core.inference.llama_cpp.subprocess.run',
        lambda argv, **kwargs: Result(),
    )
    assert parse_service_address(status) == ('localhost', 8155)
    assert parse_service_socket(status) == str(sock)
    adapter = LlamaCppAdapter()
    assert adapter.background_service_address(settings, tmp_path) == ('127.0.0.1', 8155)

    # A stale or unrelated lock file must not override the displayed endpoint.
    (sock.parent / 'service.json').write_text(json.dumps({
        'pid': 111, 'args': ['serve', '--host', '0.0.0.0'],
    }), encoding='utf-8')
    assert adapter.background_service_address(settings, tmp_path) == ('localhost', 8155)


def test_llama_cpp_service_probe_and_stop(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    tts = _exe(tmp_path, 'llama-tts')
    model = _model(tmp_path)
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe), 'tts': str(tts)}})
    adapter = LlamaCppAdapter()
    server_plan = adapter.prepare(_spec(model), settings, app_dir=tmp_path)
    tts_plan = adapter.prepare(
        _spec(model, mode='tts', prompt='hi', output_path=str(tmp_path / 'out.wav')),
        settings, app_dir=tmp_path,
    )

    class Result:
        def __init__(self, stdout, returncode=0):
            self.stdout = stdout
            self.returncode = returncode

    outputs = [
        Result('service is not running\n', 1),
        Result('service stopped\n'),
        Result('service is not running\n', 1),
        Result('service is running (pid 987)\n'),
        Result("error: unknown command 'service'\n", 1),
    ]
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        return outputs.pop(0)

    monkeypatch.setattr('hf_model_manager.core.inference.llama_cpp.subprocess.run', fake_run)
    assert adapter.background_service_running(server_plan, settings, tmp_path) is False
    assert adapter.stop_background_service(server_plan, settings, tmp_path) is True
    assert adapter.background_service_running(server_plan, settings, tmp_path) is True
    assert adapter.background_service_running(server_plan, settings, tmp_path) is None
    assert adapter.background_service_running(tts_plan, settings, tmp_path) is None
    assert [argv for argv, _ in calls] == [
        [str(exe.resolve()), 'service', 'status'],
        [str(exe.resolve()), 'service', 'stop'],
        [str(exe.resolve()), 'service', 'status'],
        [str(exe.resolve()), 'service', 'status'],
        [str(exe.resolve()), 'service', 'status'],
    ]
    assert all(kwargs['cwd'] == str(exe.resolve().parent) for _, kwargs in calls)
    assert all(kwargs['stderr'] == subprocess.STDOUT for _, kwargs in calls)


def test_llama_cpp_stop_service_falls_back_to_pid_on_timeout(tmp_path, monkeypatch):
    exe = _exe(tmp_path, 'llama')
    model = _model(tmp_path)
    settings = Settings(engine_paths={'llama.cpp': {'server': str(exe)}})
    adapter = LlamaCppAdapter()
    plan = adapter.prepare(_spec(model), settings, app_dir=tmp_path)
    calls = []
    killed = []

    class Result:
        returncode = 0
        stdout = ''

    def fake_run(argv, **kwargs):
        calls.append(list(argv[1:]))
        if argv[1] == 'stop':
            raise subprocess.TimeoutExpired(argv, kwargs.get('timeout', 0))
        result = Result()
        result.stdout = (
            'service is not running\n' if killed
            else 'service is running (pid 4321)\n'
        )
        return result

    monkeypatch.setattr('hf_model_manager.core.inference.llama_cpp.subprocess.run', fake_run)
    monkeypatch.setattr(
        LlamaCppAdapter, '_kill_service_pid', staticmethod(lambda pid: killed.append(pid)),
    )
    assert adapter.stop_background_service(plan, settings, tmp_path) is True
    assert killed == [4321]
    assert calls == [
        ['service', 'stop'], ['service', 'status'], ['service', 'status'],
    ]


def test_manager_stops_owned_service_after_last_run_exits(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: False,
    )
    stopped = []
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: stopped.append(plan.port) or True,
    )
    first = manager.start(_spec(model, port=8150))
    second = manager.start(_spec(model, model_id='org/other', model_name='Other', port=8151))
    manager.stop(first.run_id)
    wait_until(lambda: manager.get(first.run_id).status == 'stopped', timeout=3)
    time.sleep(0.1)
    assert stopped == []
    manager.stop(second.run_id)
    wait_until(lambda: manager.get(second.run_id).status == 'stopped', timeout=3)
    assert stopped == [8151]
    first_log = Path(first.log_path).read_text(encoding='utf-8')
    second_log = Path(second.log_path).read_text(encoding='utf-8')
    assert '后台服务: 由本次运行启动' in second_log
    assert '后台服务已停止' in second_log
    assert '后台服务已停止' not in first_log


def test_manager_leaves_preexisting_service_running(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: True,
    )
    stopped = []
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: stopped.append(plan) or True,
    )
    run = manager.start(_spec(model, port=8152))
    manager.stop(run.run_id)
    wait_until(lambda: manager.get(run.run_id).status == 'stopped', timeout=3)
    assert stopped == []
    log = Path(run.log_path).read_text(encoding='utf-8')
    assert '后台服务: 复用已有服务' in log
    assert '后台服务已停止' not in log


def test_manager_reuses_running_service_endpoint_for_second_model(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: True,
    )
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_address',
        lambda self, settings, app_dir=None: ('127.0.0.1', 8155),
    )
    stopped = []
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: stopped.append(plan.port) or True,
    )
    first = manager.start(_spec(model, port=8155))
    second = manager.start(_spec(model, model_id='org/other', model_name='Other', port=8160))
    assert first.status == second.status == 'running'
    assert first.host == second.host == '127.0.0.1'
    assert first.port == second.port == 8155
    second_argv = list(second.argv)
    port_idx = second_argv.index('--port')
    assert second_argv[port_idx:port_idx + 2] == ['--port', '8155']
    manager.stop(first.run_id)
    manager.stop(second.run_id)
    wait_until(lambda: manager.get(second.run_id).status == 'stopped', timeout=3)
    assert stopped == []


def test_manager_stops_owned_service_when_run_exits_naturally(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: False,
    )
    stopped = []
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: stopped.append(plan.port) or True,
    )
    run = manager.start(_spec(model, port=8153))
    FakePopen.instances[-1].finish(0)
    wait_until(lambda: manager.get(run.run_id).status == 'completed', timeout=3)
    assert stopped == [8153]
    log = Path(run.log_path).read_text(encoding='utf-8')
    assert '后台服务已停止' in log


def test_manager_legacy_build_still_kills_process_tree(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    stopped = []
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: stopped.append(plan) or True,
    )
    run = manager.start(_spec(model, port=8154))
    manager.stop(run.run_id)
    wait_until(lambda: manager.get(run.run_id).status == 'stopped', timeout=3)
    assert FakePopen.instances[-1].terminated
    assert stopped == []
    log = Path(run.log_path).read_text(encoding='utf-8')
    assert '后台服务:' not in log


def test_manager_stopping_service_client_terminates_only_the_client(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    monkeypatch.setattr(
        LlamaCppAdapter, 'background_service_running',
        lambda self, plan, settings, app_dir=None: False,
    )
    monkeypatch.setattr(
        LlamaCppAdapter, 'stop_background_service',
        lambda self, plan, settings, app_dir=None: True,
    )
    run = manager.start(_spec(model, port=8155))
    proc = FakePopen.instances[-1]
    monkeypatch.setattr(
        manager_module.InferenceManager, '_terminate_tree',
        staticmethod(lambda process, graceful=True: pytest.fail('service client must not tree-kill')),
    )
    manager.stop(run.run_id)
    wait_until(lambda: manager.get(run.run_id).status == 'stopped', timeout=3)
    assert proc.terminated and not proc.killed


@pytest.mark.skipif(os.name != 'nt', reason='taskkill is Windows-only')
def test_manager_windows_tree_stop_uses_taskkill(inf_env, monkeypatch):
    manager, store, events, model = inf_env
    run = manager.start(_spec(model, port=8156))
    proc = FakePopen.instances[-1]
    proc._handle = object()
    calls = []

    class Done:
        returncode = 0

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return Done()

    monkeypatch.setattr(manager_module.subprocess, 'run', fake_run)
    manager.stop(run.run_id)
    wait_until(lambda: manager.get(run.run_id).status == 'stopped', timeout=3)
    assert calls == [['taskkill', '/PID', '4242', '/T', '/F']]
    assert proc.killed and not proc.terminated
