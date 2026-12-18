"""Read scanned price lists with a local vision model, or Tesseract when there is none."""

import gc
import hashlib
import io
import json
import os
import subprocess
import time

from scan_rows import SOURCE, Reject, build_rows

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ANSWER_DIR = os.path.join(ROOT, "data", "scans", "answers")
MODEL = "mlx-community/PaddleOCR-VL-1.6-4bit"
PROMPT = "Table Recognition:"
MAX_TOKENS = 4096
DPI = 200


class NoReaderError(ValueError):
    """Neither the model nor Tesseract could read a scan on this computer."""


def render_pages(pdf_path: str) -> list[bytes]:
    import pypdfium2

    images = []
    with pypdfium2.PdfDocument(pdf_path) as pdf:
        for page in pdf:
            png = io.BytesIO()
            page.render(scale=DPI / 72, grayscale=True).to_pil().save(png, "PNG")
            images.append(png.getvalue())
    return images


def read_tesseract(images: list[bytes]) -> tuple[list[dict | None], str]:
    """Return each page's text and seconds, or None for the pages it couldn't read, and why."""
    answers = []
    try:
        for image in images:
            started = time.perf_counter()
            result = subprocess.run(["tesseract", "-", "-", "--psm", "6", "--dpi", str(DPI)],
                                    input=image, capture_output=True, check=True)
            answers.append({"text": result.stdout.decode(), "seconds": time.perf_counter() - started})
    except (OSError, subprocess.CalledProcessError) as exc:
        return answers + [None] * (len(images) - len(answers)), f"Tesseract: {exc}"
    return answers, ""


def _load_model():
    os.environ["HF_HUB_OFFLINE"] = "1"
    import mlx_vlm
    from mlx_vlm.prompt_utils import apply_chat_template
    from PIL import Image

    model, processor = mlx_vlm.load(MODEL)
    prompt = apply_chat_template(processor, model.config, PROMPT, num_images=1)

    def ask(image: bytes) -> str:
        page = Image.open(io.BytesIO(image)).convert("RGB")
        answer = mlx_vlm.generate(model, processor, prompt, image=[page],
                                  max_tokens=MAX_TOKENS, temperature=0.0)
        if answer.generation_tokens >= MAX_TOKENS:
            raise RuntimeError("the answer was cut off")
        return answer.text

    return ask


def _answer_path(image: bytes) -> str:
    key = hashlib.sha256(f"{MODEL}\n{PROMPT}\n".encode() + image).hexdigest()
    return os.path.join(ANSWER_DIR, f"{key}.json")


def _unload_model() -> None:
    import mlx.core

    gc.collect()
    mlx.core.clear_cache()


def _saved_answer(image: bytes) -> dict | None:
    path = _answer_path(image)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_answer(image: bytes, answer: dict) -> None:
    path = _answer_path(image)
    os.makedirs(ANSWER_DIR, exist_ok=True)
    with open(f"{path}.partial", "w", encoding="utf-8") as f:
        json.dump(answer, f)
    os.replace(f"{path}.partial", path)


def read_vision(images: list[bytes]) -> tuple[list[dict | None], str]:
    """Like read_tesseract, but reuses the model's saved answer for an image it has read before."""
    answers = [_saved_answer(image) for image in images]
    missing = [i for i, answer in enumerate(answers) if answer is None]
    if not missing:
        return answers, ""
    try:
        ask = _load_model()
    except Exception as exc:
        return answers, f"{MODEL} didn't load: {type(exc).__name__}: {exc}"
    error = ""
    for i in missing:
        started = time.perf_counter()
        try:
            answers[i] = {"text": ask(images[i]), "seconds": time.perf_counter() - started}
        except Exception as exc:
            error = f"{MODEL} failed: {type(exc).__name__}: {exc}"
            continue
        _save_answer(images[i], answers[i])
    del ask
    _unload_model()
    return answers, error


def read_scan(pdf_path: str) -> tuple[list[dict], list[Reject]]:
    """Read a scanned price list into shared-format rows, and problems with a reason.

    Raises NoReaderError when no page could be read, so that the scan can be read later."""
    original_file = os.path.basename(pdf_path)
    try:
        images = render_pages(pdf_path)
    except RuntimeError as exc:
        return [], [Reject(SOURCE, f"the PDF can't be opened: {exc}", {"original_file": original_file})]
    answers, error = read_vision(images)
    missing = [i for i, answer in enumerate(answers) if answer is None]
    unread = []
    if missing:
        pages = ", ".join(str(i + 1) for i in missing)
        print(f"{original_file}: reading page {pages} with Tesseract instead. {error}")
        fallback, fallback_error = read_tesseract([images[i] for i in missing])
        for i, answer in zip(missing, fallback):
            answers[i] = answer
            if answer is None:
                unread.append(Reject(SOURCE, f"page {i + 1} wasn't read: {error} {fallback_error}",
                                     {"original_file": original_file, "page": i + 1}))
        if not any(answers):
            raise NoReaderError(f"the PDF is a scan, and is waiting for a scan reader. {error} {fallback_error}")
    by_tesseract = len(missing) - len(unread)
    for pages, reader in ((len(images) - len(missing), MODEL), (by_tesseract, "Tesseract")):
        if pages:
            print(f"{original_file}: read {pages} of {len(images)} pages with {reader}")
    rows, problems = build_rows([answer and answer["text"] for answer in answers], original_file)
    return rows, unread + problems
