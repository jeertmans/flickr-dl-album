import json
import os
import time
from multiprocessing import Process, Queue
from pathlib import Path

import requests
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait
from tqdm import tqdm


def main() -> None:
    url = (
        "https://www.flickr.com/photos/photoclubmontalbanais/albums/72177720327349797/"
    )
    options = webdriver.FirefoxOptions()
    options.add_argument("--headless")  # Run in headless mode for testing without GUI

    page_timeout = 160  # seconds
    load_images_timeout = 160  # seconds
    loading_dots_timeout = 20  # seconds

    image_ext = ".jpg"

    folder = Path("images")
    folder.mkdir(exist_ok=True)

    num_images = 10_000

    width = len(str(num_images))

    num_processes = min(32, os.cpu_count() or 4)
    num_processes = 1

    skip_existing = True

    sleep_between_requests = 2.0  # seconds

    only_collect_links = True
    only_download_images = False

    assert not (
        only_collect_links and only_download_images
    ), "You cannot set both only_collect_links and only_download_images to True."

    if only_collect_links:
        desc = "Collecting image links"
    elif only_download_images:
        desc = "Downloading images"
    else:
        desc = "Collecting image links and downloading images"

    with (
        open("bak.txt", "a") as bak_file,
        tqdm(desc=desc) as bar,
    ):
        try:
            last_image_number = int(open("bak.txt").readlines()[-1].split(":")[0]) + 1
        except (FileNotFoundError, IndexError):
            last_image_number = 0

        if last_image_number >= 100:
            page_number = last_image_number // 100
            url = f"{url}/page{page_number + 1}/"
            print(f"Resuming from image number {last_image_number}, starting from page {page_number + 1}.")
            image_number = page_number * 100
        else:
            image_number = 0
            page_number = 0


        def download_image_from_links(task_queue: Queue) -> None:
            for link, image_number in iter(task_queue.get, "STOP"):
                if only_collect_links:
                    done_queue.put(None)
                    continue
                dest = folder / f"{image_number:0{width}d}{image_ext}"
                if dest.exists() and skip_existing:
                    continue
                resp = requests.get(link)
                if resp.status_code != 200:
                    print(f"Failed to download {link}: {resp.status_code}")
                    continue
                with open(dest, "wb") as f:
                    f.write(resp.content)

                done_queue.put(None)

                if sleep_between_requests > 0:
                    time.sleep(sleep_between_requests)

        def update_progress_bar(done_queue: Queue) -> None:
            while True:
                done_queue.get()
                bar.update(1)

        task_queue = Queue()
        done_queue = Queue()

        for _ in range(num_processes):
            Process(target=download_image_from_links, args=(task_queue,)).start()

        Process(target=update_progress_bar, args=(done_queue,), daemon=True).start()

        if only_download_images:
            with open("links.json") as f:
                links = json.load(f)

                for image_number, link in links.items():
                    task_queue.put((link, image_number))
        else:
            links_dict = {}
            with webdriver.Firefox(options=options) as driver:
                driver.get(url)

                try:
                    iframe = WebDriverWait(driver, timeout=page_timeout).until(
                        EC.presence_of_element_located(
                            (By.XPATH, "//iframe[@class='truste_popframe']")
                        )
                    )
                    driver.switch_to.frame(iframe)
                    WebDriverWait(driver, timeout=page_timeout).until(
                        EC.element_to_be_clickable((By.CLASS_NAME, "rejectAll"))
                    ).click()
                    WebDriverWait(driver, timeout=page_timeout).until(
                        EC.element_to_be_clickable((By.CLASS_NAME, "close"))
                    ).click()
                    driver.switch_to.default_content()
                except TimeoutException:
                    print("No cookie consent popup found or it took too long to load.")

                while True:
                    page_number += 1
                    try:
                        next_page = (
                            WebDriverWait(driver, timeout=page_timeout)
                            .until(
                                EC.presence_of_element_located(
                                    (
                                        By.XPATH,
                                        "//a[@data-track='paginationRightClick']",
                                    )
                                )
                            )
                            .get_attribute("href")
                        )
                    except TimeoutException:
                        next_page = None

                    while True:
                        driver.execute_script(
                            "window.scrollTo(0, document.body.scrollHeight)"
                        )
                        try:
                            loading_dots = WebDriverWait(
                                driver, timeout=loading_dots_timeout
                            ).until(
                                EC.presence_of_element_located(
                                    (By.CLASS_NAME, "flickr-dots")
                                )
                            )
                            try:
                                WebDriverWait(
                                    driver, timeout=load_images_timeout
                                ).until(EC.staleness_of(loading_dots))
                            except TimeoutException:
                                pass  # Still loading images, continue scrolling
                        except TimeoutException:
                            break

                    links = [
                        link.get_attribute("href")
                        for link in driver.find_elements(By.CLASS_NAME, "photo-link")
                    ]

                    assert len(links) == 100, f"Only {len(links)} links found on page {page_number}, expected 100."

                    if last_image_number > image_number:
                        delta: int = min(len(links), max(last_image_number - image_number, 0))
                        links = links[delta:]
                        image_number += delta
                        print(f"(Page {page_number}) Skipping {delta} images, starting from image number {image_number}")

                    for link in links:
                        driver.get(link)
                        WebDriverWait(driver, timeout=page_timeout).until(
                            EC.element_to_be_clickable(
                                (
                                    By.XPATH,
                                    "//div[@class='engagement-item download ']//a",
                                )
                            )
                        ).click()
                        download_link = (
                            WebDriverWait(driver, timeout=page_timeout)
                            .until(
                                EC.presence_of_element_located(
                                    (
                                        By.XPATH,
                                        "//li[@class='download-size-item Original']",
                                    )
                                )
                            )
                            .find_element(By.CLASS_NAME, "download-image-size")
                            .get_attribute("href")
                        )

                        if only_collect_links:
                            bak_file.write(f"{image_number:0{width}d}:{download_link}\n")
                            links_dict[image_number] = download_link

                        task_queue.put((download_link, image_number))
                        image_number += 1

                    if next_page is None:
                        print("No next page found, breaking the loop.")
                        break

                    driver.get(next_page)

            if only_collect_links:
                with open("links.json", "w") as f:
                    json.dump(links_dict, f, indent=4)

        for _ in range(num_processes):
            task_queue.put("STOP")


if __name__ == "__main__":
    main()
