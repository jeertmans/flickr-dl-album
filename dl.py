import requests
import time
from pathlib import Path

from tqdm import tqdm


if __name__ == "__main__":
    folder = Path("triathlon_images")
    folder.mkdir(exist_ok=True)
    image_ext = ".jpg"  # Image file extension

    with open("bak.txt") as f:
        lines = f.read().splitlines()

    for line in tqdm(lines):
        image_name, link = line.split(":", 1)
        file = folder / f"{image_name}{image_ext}"

        if not file.exists():
            resp = requests.get(link.strip())
            if resp.status_code == 200:
                with open(file, "wb") as f:
                    f.write(resp.content)

            time.sleep(2)