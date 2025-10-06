import os
import csv
import time
import random
from urllib.parse import urljoin
import urllib.robotparser
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

BASE = "https://motchillx.fm"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MovieCrawler/1.0)"}
MAX_WORKERS = 8  # số luồng song song

# --- Setup Selenium headless ---
options = Options()
options.add_argument("--headless")
options.add_argument("--disable-gpu")
options.add_argument("--no-sandbox")

driver = webdriver.Chrome(
    service=Service(ChromeDriverManager().install()), options=options
)
wait = WebDriverWait(driver, 10)

# ✅ Hàm làm sạch text
def clean_text(text):
    if not text:
        return ""
    return " ".join(text.split())

# ✅ Hàm request an toàn với retry
def safe_request(url, retries=3, delay=2):
    for i in range(retries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=10)
            resp.raise_for_status()
            return resp
        except Exception as e:
            print(f"⚠️ Lỗi khi tải {url}, lần {i+1}/{retries}: {e}")
            time.sleep(delay + random.uniform(0.5, 2))
    return None

# --- Kiểm tra robots.txt ---
def can_fetch(url, user_agent="*"):
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(urljoin(BASE, "/robots.txt"))
    try:
        rp.read()
        return rp.can_fetch(user_agent, url)
    except:
        return False

# --- Lấy tất cả trang phân trang của 1 danh mục ---
def get_listing_pages(category_url, max_pages=200):
    pages = []
    for page in range(1, max_pages + 1):
        url = f"{category_url}?page={page}"
        resp = safe_request(url)
        if not resp:
            break
        soup = BeautifulSoup(resp.text, "html.parser")
        movie_links = soup.select("a[href*='/phim/']")
        if not movie_links:
            print(f"⛔ Hết phim ở trang {page}, dừng lại.")
            break
        pages.append(url)
    return pages

# --- Lấy link phim từ 1 trang listing ---
def get_movie_links_from_listing(page_url):
    links = set()
    resp = safe_request(page_url)
    if not resp:
        return links
    soup = BeautifulSoup(resp.text, "html.parser")
    for a in soup.select("a[href*='/phim/']"):
        href = a.get("href")
        if href and "/phim/" in href:
            links.add(urljoin(BASE, href))
    return links

# --- Crawl chi tiết 1 phim ---
def extract_movie_data(movie_url):
    if not can_fetch(movie_url):
        print("[robots.txt chặn] ", movie_url)
        return None

    html = None
    resp = safe_request(movie_url)
    if resp:
        html = resp.text
    else:
        # fallback selenium nếu request thất bại
        try:
            driver.get(movie_url)
            time.sleep(2)  # đảm bảo page load
            html = driver.page_source
        except Exception as e:
            print("⚠️ Lỗi mở trang:", movie_url, e)
            return None

    soup = BeautifulSoup(html, "html.parser")
    data = {}

    # Lấy description
    desc_tag = soup.select_one("div.sketch.content[itemprop='description']")
    description = desc_tag.text.strip() if desc_tag else ""

    # Meta
    metas = {m.get("property") or m.get("name"): m.get("content", "") for m in soup.find_all("meta")}

    data["title"] = metas.get("og:title") or (soup.title.string if soup.title else "")
    data["description"] = description or metas.get("description") or metas.get("og:description", "")
    data["release_date"] = metas.get("article:published_time") or metas.get("video:release_date", "")
    data["genres"] = metas.get("article:section") or metas.get("video:tag") or metas.get("article:tag", "")
    data["actors"] = metas.get("video:actor", "")
    data["director"] = metas.get("video:director", "")
    data["duration"] = metas.get("video:duration", "")

    # Rating
    rating = ""
    agg = soup.find(attrs={"itemtype": "http://schema.org/AggregateRating"})
    if agg:
        rv = agg.find(attrs={"itemprop": "ratingValue"})
        if rv:
            rating = rv.get("content", "") or rv.text
    data["rating"] = rating or metas.get("rating") or metas.get("og:rating", "")

    # Images
    imgs = [tag.get("content") for tag in soup.find_all("meta", {"property": "og:image"}) if tag.get("content")]
    data["images"] = "|".join(imgs)

    # Country / Year / Episodes / Status
    data["country"] = ""
    data["year"] = ""
    data["episodes"] = ""
    data["status"] = ""
    for li in soup.select("ul.movie-info li"):
        text = li.get_text(strip=True)
        if "Quốc gia" in text:
            data["country"] = text.replace("Quốc gia:", "").strip()
        elif "Năm" in text:
            data["year"] = text.replace("Năm sản xuất:", "").strip()
        elif "Tập" in text:
            data["episodes"] = text.replace("Số tập:", "").strip()
        elif "Tình trạng" in text:
            data["status"] = text.replace("Tình trạng:", "").strip()

    data["source_url"] = movie_url
    cleaned = {k: clean_text(v) for k, v in data.items()}

    # In dữ liệu đang crawl ra console
    print(f"🎬 Crawl xong: {cleaned['title']} ({cleaned['source_url']})")
    return cleaned

# --- Lưu CSV ---
def save_movies(rows, country_name):
    folder = os.path.join("Movies_by_country12", country_name)
    os.makedirs(folder, exist_ok=True)
    csv_path = os.path.join(folder, "movies.csv")
    exists = os.path.exists(csv_path)

    keys = [
        "title", "description", "release_date", "genres", "actors", "director",
        "duration", "rating", "country", "year", "episodes", "status", "images", "source_url"
    ]

    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        if not exists:
            writer.writeheader()
        for r in rows:
            writer.writerow(r)

# --- Đọc danh sách phim đã crawl ---
def load_crawled_urls(country_name):
    folder = os.path.join("Movies_by_country12", country_name)
    csv_path = os.path.join(folder, "movies.csv")
    crawled = set()
    if os.path.exists(csv_path):
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if "source_url" in row:
                    crawled.add(row["source_url"])
    return crawled

# --- Crawl danh mục với đa luồng ---
def crawl_country(country_name, cat_url):
    print(f"\n🌍 Crawl danh mục {country_name}: {cat_url}")
    pages = get_listing_pages(cat_url)
    all_movie_urls = set()
    for p in pages:
        all_movie_urls.update(get_movie_links_from_listing(p))

    print(f" → Tổng số phim tìm thấy: {len(all_movie_urls)}")
    crawled_urls = load_crawled_urls(country_name)
    print(f" → Đã crawl {len(crawled_urls)} phim trước đó.")
    pending_urls = list(all_movie_urls - crawled_urls)
    print(f" → Cần crawl thêm {len(pending_urls)} phim")

    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_url = {executor.submit(extract_movie_data, url): url for url in pending_urls}
        for future in as_completed(future_to_url):
            try:
                data = future.result()
                if data:
                    results.append(data)
            except Exception as e:
                url = future_to_url[future]
                print(f" ❌ Lỗi {url}: {e}")

    # Ghi CSV 1 lần sau khi crawl xong danh mục
    if results:
        save_movies(results, country_name)
        print(f"✅ Đã lưu {len(results)} phim vào folder {country_name}")

# --- Crawl tất cả ---
def crawl_all_by_country():
    category_paths = [
        "/quoc-gia/ba-lan", "/quoc-gia/bo-dao-nha", "/quoc-gia/dan-mach", "/quoc-gia/nam-phi",
        "/quoc-gia/mexico", "/quoc-gia/indonesia", "/quoc-gia/na-uy", "/quoc-gia/ha-lan",
        "/quoc-gia/thuy-si", "/quoc-gia/tay-ban-nha", "/quoc-gia/nga", "/quoc-gia/duc",
        "/quoc-gia/au-my", "/quoc-gia/han-quoc", "/quoc-gia/trung-quoc", "/quoc-gia/thai-lan",
        "/quoc-gia/canada", "/quoc-gia/nhat-ban", "/quoc-gia/tho-nhi-ky", "/quoc-gia/anh",
        "/quoc-gia/thuy-dien", "/quoc-gia/hong-kong", "/quoc-gia/an-do", "/quoc-gia/brazil",
        "/quoc-gia/uc", "/quoc-gia/phap", "/quoc-gia/y", "/quoc-gia/quoc-gia-khac"
    ]
    for path in category_paths:
        country_name = path.split("/")[-1].replace("-", " ").title()
        cat_url = urljoin(BASE, path)
        crawl_country(country_name, cat_url)

    print("\n✅ Crawl xong tất cả quốc gia!")

if __name__ == "__main__":
    crawl_all_by_country()
    driver.quit()
