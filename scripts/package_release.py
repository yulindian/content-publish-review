"""Build a distributable ZIP strictly from the reviewed manifest. Never include local extras."""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]


def build(out):
    manifest = ROOT/'package-manifest.json'
    config = json.loads(manifest.read_text(encoding='utf8'))
    files = {'package-manifest.json':manifest.read_bytes()}
    for row in config['files']:
        name = row['path']
        path = (ROOT/name).resolve()
        if (name in files or not path.is_relative_to(ROOT) or path.relative_to(ROOT).as_posix()!=name
            or '..' in PurePosixPath(name).parts):
            raise ValueError('不安全或重复的清单路径')
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=row['sha256']:
            raise ValueError('文件与分发清单不符：'+name)
        files[name] = data
    out.mkdir(exist_ok=False,parents=True)
    dest=out/('content-publish-review-'+config['version']+'.zip')
    with ZipFile(dest,'x',compression=ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr('content-publish-review/'+name,data)
    with ZipFile(dest) as z:
        if z.testzip() is not None:
            raise ValueError('压缩包校验失败')
    digest=hashlib.sha256(dest.read_bytes()).hexdigest()
    (out/'SHA256SUMS.txt').write_text(digest+'  '+dest.name+'\n',encoding='ascii')
    print(dest, digest)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    build(parser.parse_args().out)
