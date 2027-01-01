import os
import sys

import pytest

from backend.paths import UnsafePath, check_file


def test_accepts_a_normal_file(tmp_path):
    f = tmp_path / "ok.mbox"
    f.write_text("x")
    assert check_file(str(f), {".mbox"}, 1024) == f.resolve()


def test_refuses_relative_missing_folder_suffix_and_size(tmp_path):
    f = tmp_path / "big.mbox"
    f.write_bytes(b"x" * 2048)
    with pytest.raises(UnsafePath, match="full path"):
        check_file("big.mbox", {".mbox"}, 4096)
    with pytest.raises(UnsafePath, match="Not found"):
        check_file(str(tmp_path / "nope.mbox"), {".mbox"}, 4096)
    with pytest.raises(UnsafePath):
        check_file(str(tmp_path), {""}, 4096)
    with pytest.raises(UnsafePath, match="Unsupported"):
        check_file(str(f), {".pdf"}, 4096)
    with pytest.raises(UnsafePath, match="larger"):
        check_file(str(f), {".mbox"}, 1024)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows system folder")
def test_refuses_windows_system_folder():
    target = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "win.ini")
    if not os.path.exists(target):
        pytest.skip("win.ini not present")
    with pytest.raises(UnsafePath, match="System folders"):
        check_file(target, {".ini"}, 10**6)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX system folder")
def test_refuses_posix_system_folder():
    with pytest.raises(UnsafePath, match="System folders"):
        check_file("/etc/hostname", {""}, 10**6)


def test_refuses_links(tmp_path):
    real = tmp_path / "real.mbox"
    real.write_text("x")
    link = tmp_path / "link.mbox"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    with pytest.raises(UnsafePath, match="Links"):
        check_file(str(link), {".mbox"}, 1024)


def test_refuses_file_inside_linked_folder(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mbox").write_text("x")
    linked = tmp_path / "chosen"
    try:
        linked.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    with pytest.raises(UnsafePath, match="Links"):
        check_file(str(linked / "secret.mbox"), {".mbox"}, 1024)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_refuses_file_inside_junction(tmp_path):
    import subprocess

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mbox").write_text("x")
    junction = tmp_path / "junction"
    r = subprocess.run(  # test setup with fixed args
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True,
        check=False,
    )
    if r.returncode != 0:
        pytest.skip("could not create a junction")
    with pytest.raises(UnsafePath):
        check_file(str(junction / "secret.mbox"), {".mbox"}, 1024)
