from pathlib import Path

import build


def test_ai_dependencies_install_torch_from_cpu_index_separately(tmp_path, monkeypatch):
    monkeypatch.setattr(build.sys, "platform", "linux")
    requirements = tmp_path / "requirements-ai.txt"
    requirements.write_text("transformers==4.57.6\nsafetensors>=0.5.3\n", encoding="utf-8")
    monkeypatch.setattr(build, "AI_REQUIREMENTS", requirements)

    calls = []
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append(command))
    build._install_ai_dependencies(Path("/fake/python"))

    assert len(calls) == 4  # Torch install, verify, HF stack install, verify.
    torch_install = calls[0]
    assert "--index-url" in torch_install
    assert build.PYTORCH_CPU_INDEX in torch_install
    assert "--only-binary=:all:" in torch_install
    assert "torch>=2.9,<3" in torch_install
    assert "--extra-index-url" not in torch_install

    requirements_install = calls[2]
    assert "--index-url" in requirements_install
    assert build.PYPI_INDEX in requirements_install
    assert "-r" in requirements_install
    assert str(requirements) in requirements_install
    assert "torch" not in requirements.read_text(encoding="utf-8").lower()


def test_macos_installs_torch_from_pypi_without_cpu_index(tmp_path, monkeypatch):
    monkeypatch.setattr(build.sys, "platform", "darwin")
    requirements = tmp_path / "requirements-ai.txt"
    requirements.write_text("transformers==4.57.6\\nsafetensors>=0.5.3\\n", encoding="utf-8")
    monkeypatch.setattr(build, "AI_REQUIREMENTS", requirements)

    calls = []
    monkeypatch.setattr(build, "run", lambda command, **kwargs: calls.append(command))
    build._install_ai_dependencies(Path("/fake/python"))

    assert len(calls) == 4
    torch_install = calls[0]
    assert "--index-url" in torch_install
    assert build.PYPI_INDEX in torch_install
    assert build.PYTORCH_CPU_INDEX not in torch_install
    assert "torch>=2.9,<3" in torch_install


def test_cpu_torch_verification_rejects_non_cpu_runtime(monkeypatch):
    captured = []
    monkeypatch.setattr(build, "run", lambda command, **kwargs: captured.append(command))
    build._verify_cpu_torch(Path("/fake/python"))
    assert captured and captured[0][0] == "/fake/python"
    assert "torch.version.cuda is None" in captured[0][-1]
    assert "Version('2.9')" in captured[0][-1]



def test_prepare_subject_model_downloads_and_checks_expected_files(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["build.py"])
    args = build.parse_args()
    model_dir = tmp_path / "yolos-tiny"
    args.subject_model_dir = model_dir
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        model_dir.mkdir(parents=True, exist_ok=True)
        for name in ("config.json", "preprocessor_config.json", "model.safetensors"):
            (model_dir / name).write_text("ok", encoding="utf-8")

    monkeypatch.setattr(build, "run", fake_run)
    result = build.prepare_subject_model(Path("/fake/python"), args)
    assert result == model_dir.resolve()
    assert calls and calls[0][1].endswith("install_subject_model.py")


def test_prepare_subject_model_is_disabled_for_no_ai(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["build.py"])
    args = build.parse_args()
    args.no_ai = True
    monkeypatch.setattr(build, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("no install")))
    assert build.prepare_subject_model(Path("/fake/python"), args) is None
