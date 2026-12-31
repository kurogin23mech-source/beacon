import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKUP = REPO_ROOT / "scripts" / "vps-backup.sh"
RESTORE = REPO_ROOT / "scripts" / "vps-restore.sh"


def _write_shims(bindir: Path, state: Path, *, dump_rc=0, aws_cp_rc=0):
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "mysqldump").write_text(
        "#!/usr/bin/env bash\n"
        f'ST="{state}"\n'
        'printf "%s\\n" "$@" > "$ST/dump_args"\n'
        'echo "-- fake dump"\n'
        f'exit {dump_rc}\n'
    )
    (bindir / "aws").write_text(
        "#!/usr/bin/env bash\n"
        f'ST="{state}"\n'
        '# forms: aws s3 cp - <dest> | aws s3 cp <src> - | aws s3 ls <uri>\n'
        'if [ "$1" = "s3" ] && [ "$2" = "cp" ]; then\n'
        '  if [ "$3" = "-" ]; then echo "$4" > "$ST/s3_dest"; cat > /dev/null;'
        f' exit {aws_cp_rc}; \n'
        '  else echo "-- fake dump"; fi\n'
        'elif [ "$1" = "s3" ] && [ "$2" = "ls" ]; then\n'
        '  echo "2026-07-17 00:00:00  100 beacon-prod-20260717T000000Z.sql.gz"\n'
        '  echo "2026-07-17 06:00:00  100 beacon-prod-20260717T060000Z.sql.gz"\n'
        'fi\n'
        'exit 0\n'
    )
    (bindir / "mysql").write_text(
        "#!/usr/bin/env bash\n"
        f'ST="{state}"\n'
        'printf "%s\\n" "$@" >> "$ST/mysql_args"\n'
        'cat > /dev/null 2>&1 || true\n'
        'exit 0\n'
    )
    for name in ("gzip", "gunzip"):
        (bindir / name).write_text("#!/usr/bin/env bash\ncat\n")
    (bindir / "logger").write_text("#!/usr/bin/env bash\nexit 0\n")
    for f in ("mysqldump", "aws", "mysql", "gzip", "gunzip", "logger"):
        (bindir / f).chmod(0o755)


def _base_env(bindir: Path):
    return {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/tmp"),
        "MYSQL_USER": "backup",
        "MYSQL_PASSWORD": "pw",
        "MYSQL_DB": "beacon",
        "BEACON_BACKUP_S3_BUCKET": "beacon-prod-backups",
        "BEACON_ENV": "prod",
        "BEACON_BACKUP_TIMESTAMP": "20260717T120000Z",
    }


def _run(script, bindir, extra_env=None, args=()):
    env = _base_env(bindir)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(["bash", str(script), *args],
                          capture_output=True, text=True, env=env)


@pytest.fixture
def bins(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    bindir = tmp_path / "bin"
    _write_shims(bindir, state)
    return state, bindir


def test_backup_uploads_to_timestamped_env_scoped_key(bins):
    state, bindir = bins
    r = _run(BACKUP, bindir)
    assert r.returncode == 0, r.stderr
    dest = (state / "s3_dest").read_text().strip()
    assert dest == ("s3://beacon-prod-backups/mysql/prod/"
                    "beacon-prod-20260717T120000Z.sql.gz"), dest


def test_backup_uses_consistent_snapshot_flags(bins):
    state, bindir = bins
    r = _run(BACKUP, bindir)
    assert r.returncode == 0, r.stderr
    args = (state / "dump_args").read_text()
    assert "--single-transaction" in args
    assert "--no-tablespaces" in args
    assert "--user=backup" in args
    assert "beacon" in args


def test_backup_fails_when_mysqldump_fails(bins, tmp_path):
    state = tmp_path / "s2"
    state.mkdir()
    bindir = tmp_path / "bin2"
    _write_shims(bindir, state, dump_rc=2)
    r = _run(BACKUP, bindir)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "退避失敗" in (r.stdout + r.stderr)


def test_backup_requires_s3_bucket(bins):
    state, bindir = bins
    r = _run(BACKUP, bindir, extra_env={"BEACON_BACKUP_S3_BUCKET": ""})
    assert r.returncode == 2
    assert "バケット未設定" in (r.stdout + r.stderr)


def test_backup_requires_mysql_user(bins):
    state, bindir = bins
    r = _run(BACKUP, bindir, extra_env={"MYSQL_USER": ""})
    assert r.returncode == 2
    assert "user 未設定" in (r.stdout + r.stderr)


def test_backup_prefers_beacon_mysql_override(bins):
    state, bindir = bins
    r = _run(BACKUP, bindir, extra_env={"BEACON_MYSQL_USER": "override_user"})
    assert r.returncode == 0, r.stderr
    assert "--user=override_user" in (state / "dump_args").read_text()


def test_verify_restores_into_scratch_db_not_prod(bins):
    state, bindir = bins
    r = _run(RESTORE, bindir, args=("verify", "--latest"))
    assert r.returncode == 0, r.stderr
    mysql_args = (state / "mysql_args").read_text()
    assert "beacon_restore_check" in mysql_args
    assert "--one-database\nbeacon\n" not in mysql_args


def test_verify_picks_latest_key(bins):
    state, bindir = bins
    r = _run(RESTORE, bindir, args=("verify", "--latest"))
    assert r.returncode == 0, r.stderr
    assert "20260717T060000Z" in (r.stdout + r.stderr)


def test_restore_into_prod_requires_force(bins):
    state, bindir = bins
    r = _run(RESTORE, bindir, args=("restore", "--latest", "--into", "beacon"))
    assert r.returncode == 2
    assert "--force" in (r.stdout + r.stderr)


def test_restore_into_prod_with_force_ok(bins):
    state, bindir = bins
    r = _run(RESTORE, bindir,
             args=("restore", "--latest", "--into", "beacon", "--force"))
    assert r.returncode == 0, r.stderr
    assert "復旧成功" in (r.stdout + r.stderr)
