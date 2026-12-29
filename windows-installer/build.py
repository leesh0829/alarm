"""Compile the installation wizard; execute only the host-native NSIS compiler."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

def source_version(config):
    source = ROOT / config['versionSource']
    if source.suffix == '.csproj':
        return ET.parse(source).findtext('.//Version')
    values = {node.targets[0].id: ast.literal_eval(node.value)
              for node in ast.parse(source.read_text(encoding='utf-8-sig')).body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    return values['VERSION']

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler')
    args = parser.parse_args()
    config = json.loads((HERE/'config.json').read_text())
    version = source_version(config)
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version):
        raise ValueError('A stable source version is required.')
    for key in ['id', 'name', 'executable', 'directory']:
        if not re.fullmatch(r'[A-Za-z0-9_. -]{1,80}', config[key]):
            raise ValueError('Unsafe installer identity.')
    compiler = args.compiler or shutil.which('makensis')
    if not compiler and os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))/'NSIS/makensis.exe'
        if candidate.is_file(): compiler = str(candidate)
    if not compiler:
        raise RuntimeError('The host-native NSIS compiler is required (Windows CI installs NSIS).')
    payload = (ROOT/config['payload']).resolve()
    icon = (ROOT/config['icon']).resolve()
    directory = (ROOT/config['output']).resolve()
    if not payload.is_file() or not icon.is_file():
        raise FileNotFoundError('Publish the application and its icon before packaging.')
    directory.mkdir(parents=True, exist_ok=True)
    output = directory/f"{config['id']}-{version}-Setup.exe"
    definitions = {'APP_ID':config['id'], 'APP_NAME':config['name'],
                   'APP_EXE':config['executable'], 'APP_VERSION':version,
                   'INSTALL_DIRECTORY':config['directory'], 'APP_ICON':str(icon),
                   'INPUT_EXE':str(payload), 'OUTPUT_FILE':str(output)}
    if config.get('machineScope'): definitions['MACHINE_SCOPE'] = '1'
    if config.get('defaults'): definitions['DEFAULTS_DIRECTORY'] = str((ROOT/config['defaults']).resolve())
    if config.get('defaultFile'):
        definitions['DEFAULT_FILE'] = str((ROOT/config['defaultFile']).resolve())
        definitions['DEFAULT_FILENAME'] = Path(config['defaultFile']).name
    prefix = '/D' if os.name == 'nt' else '-D'
    subprocess.run([compiler, *[prefix+k+'='+v for k,v in definitions.items()], str(HERE/'setup.nsi')], check=True)
    metadata = {'applicationId':config['applicationId'], 'version':version, 'format':'nsis',
                'assetUrl':f"https://github.com/{config['repository']}/releases/download/v{version}/{output.name}",
                'releaseUrl':f"https://github.com/{config['repository']}/releases/tag/v{version}",
                'size':output.stat().st_size, 'sha256':hashlib.sha256(output.read_bytes()).hexdigest()}
    (directory/'setup-windows.json').write_text(json.dumps(metadata, indent=2)+'\n', encoding='utf-8')
    print('Wizard ready:', output.name)

if __name__ == '__main__':
    main()
