$ErrorActionPreference = "Stop"

python -m pytest -q

Write-Host "== safety: fail fixture =="
powerproof safety check examples/hv_400v_fail_snapshot.json --insulation reinforced --html runs/hv_400v_fail_report.html

Write-Host "== safety: pass fixture =="
powerproof safety check examples/hv_400v_pass_snapshot.json --insulation reinforced --fail-on-violation

Write-Host "== design plans =="
powerproof design plan examples/buck_5v2a.yaml --out runs/buck_5v2a
powerproof design plan examples/buck_3v3_3a.yaml --out runs/buck_3v3_3a
powerproof design plan examples/boost_12v1p5a.yaml --out runs/boost_12v1p5a

Write-Host "== averaged simulation =="
powerproof design simulate examples/buck_5v2a.yaml --out runs/buck_5v2a
powerproof design simulate examples/buck_3v3_3a.yaml --out runs/buck_3v3_3a
powerproof design simulate examples/boost_12v1p5a.yaml --out runs/boost_12v1p5a

Write-Host "== done: see runs/ =="

