import subprocess, sys, pathlib, xml.etree.ElementTree as ET
root = pathlib.Path(__file__).resolve().parents[1]
junit = root / 'build' / 'junit.xml'
junit.parent.mkdir(parents=True, exist_ok=True)
proc = subprocess.run([sys.executable,'-m','pytest','-q',f'--junitxml={junit}'], cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace')
out = proc.stdout + proc.stderr
try:
    s = ET.parse(junit).getroot().find('testsuite')
    line = f"junit: tests={s.get('tests')} failures={s.get('failures')} errors={s.get('errors')} skipped={s.get('skipped')}"
except Exception as exc:
    line = f'junit: unavailable ({exc})'
target = root / 'docs' / 'checks' / 'pytest.log'
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(out.rstrip() + '\n' + line + f'\nexit_code={proc.returncode}\n', encoding='utf-8', newline='\n')
print(line, 'exit', proc.returncode)