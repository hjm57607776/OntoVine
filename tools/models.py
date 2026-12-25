"""Install only immutable, SHA-256 checked BGE assets. Never run on service startup."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

from team_memory import retrieval, session_semantic

MODELS = {
    "zh": ("75c43b069aac4d136ba6bc1122f995fedcfd2781", retrieval.MODEL, retrieval.DIGEST),
    "en": ("ea104dacec62c0de699686887e3f920caeb4f3e3", session_semantic.ROOT, session_semantic.FILES),
}


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        result = sha256()
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(part)
    return result.hexdigest() == digest


def install(lang, *, source=None, download=False):
    revision, folder, files = MODELS[lang]
    missing = {name: digest for name, digest in files.items() if not valid(folder / name, digest)}
    if not missing:
        print(f"{lang}  已校验 {folder.name}")
        return
    if source is None and not download:
        raise ValueError(f"{lang}  缺失或摘要不符 {', '.join(missing)}")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        for name, digest in missing.items():
            target = Path(temp) / name
            if source is not None:
                shutil.copyfile(source / folder.name / name, target)
            else:
                remote = "onnx/" + name if name.endswith(".onnx") else name
                url = f"https://huggingface.co/Xenova/bge-small-{lang}-v1.5/resolve/{revision}/{remote}"
                with urlopen(url, timeout=90) as response, target.open("wb") as stream:
                    shutil.copyfileobj(response, stream)
            if not valid(target, digest):
                raise ValueError(f"{name} 的 SHA-256 不匹配，未替换已有文件。")
        for name in missing:
            (Path(temp) / name).replace(folder / name)
    print(f"{lang}  已安装并校验 {folder.name}")


def main():
    parser = argparse.ArgumentParser(description="校验本地向量模型。仅显式选择 --download 时联网。")
    parser.add_argument("--language", choices=["zh", "en", "all"], default="zh")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", type=Path, help="包含 bge 和/或 bge-en 子目录的本地目录")
    mode.add_argument("--download", action="store_true", help="从 Hugging Face 获取指定版本")
    args = parser.parse_args()
    try:
        for lang in MODELS if args.language == "all" else [args.language]:
            install(lang, source=args.source, download=args.download)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"模型检查未通过。{exc}\n")


if __name__ == "__main__":
    main()
