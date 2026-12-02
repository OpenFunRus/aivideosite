"""Adapter executed with the isolated upstream LATO.2 Python, never the web venv."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace


def main():
    mode, repo = sys.argv[1:3]
    repo = Path(repo).resolve()
    sys.path.insert(0, str(repo))
    spec = importlib.util.spec_from_file_location(
        "_lato_image", repo / "scripts" / "image_e2e_inference.py")
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    from PIL import Image
    import numpy as np
    if mode == "prepare":
        source, destination, padding = sys.argv[3:6]
        remover = upstream.BackgroundRemover(str(repo / "ckpt" / "rembg"), upstream.torch.device("cuda"))
        image = upstream.crop_foreground(
            upstream.load_rgba(source, remover), float(padding), upstream.SS_COND_RESOLUTION)
        Image.fromarray(image).save(destination, format="PNG")
    elif mode == "generate":
        # Reuse the pinned upstream inference stages, bypass only image matting/cropping.
        # The PNG sent to DINO is exactly the PNG returned to the browser.
        def prepared(path, unused):
            with Image.open(path) as image:
                if image.mode != "RGB" or image.size != (upstream.SS_COND_RESOLUTION,) * 2:
                    raise ValueError("Invalid prepared conditioning image")
                return np.array(image)
        def identity(image, padding, size):
            if image.shape != (size, size, 3):
                raise ValueError("Conditioning resolution mismatch")
            return image
        upstream.BackgroundRemover = lambda *a, **k: SimpleNamespace(model_dir="prepared PNG")
        upstream.load_rgba = prepared
        upstream.crop_foreground = identity
        sys.argv = [str(repo / "scripts" / "image_e2e_inference.py"), *sys.argv[3:]]
        upstream.main()
    else:
        raise ValueError("Unknown LATO adapter mode")


if __name__ == "__main__":
    main()
