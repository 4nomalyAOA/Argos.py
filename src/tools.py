import os
import httpx
import json
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from tqdm import tqdm
from urllib.robotparser import RobotFileParser

OUTPUT_DIR = "output" #every file produced by a scan goes here (ignored by git)
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]") #everything but tab and newline
UNSAFE_FILE_CHARS = re.compile(r"[^\w.-]")

def strip_control_chars(text):
    """Scraped text is printed: without this, a page could inject terminal escape sequences"""
    return CONTROL_CHARS.sub("", text)

def parse_html(html):
    """BeautifulSoup with every text and attribute cleaned, HTML entities included"""
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(string=CONTROL_CHARS.search):
        node.replace_with(type(node)(strip_control_chars(node))) #type() keeps comments as comments
    for tag in soup.find_all(True):
        for name, value in tag.attrs.items():
            if isinstance(value, str):
                tag.attrs[name] = strip_control_chars(value)
    return soup

def image_file_name(img_url, index):
    """File name taken from the URL, which is untrusted: no path and no hidden file"""
    name = UNSAFE_FILE_CHARS.sub("_", img_url.split("?")[0].split("/")[-1]).lstrip(".")
    return name[-100:] or f"image_{index}.jpg"

def output_path(name):
    """Returns the path of a file inside OUTPUT_DIR and creates that folder if needed"""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    return os.path.join(OUTPUT_DIR, name)

def output_subdirectory(name):
    """Path of a folder strictly inside OUTPUT_DIR, or None if name points elsewhere"""
    path = output_path(name.strip())
    root = os.path.realpath(OUTPUT_DIR)
    target = os.path.realpath(path)
    if target == root or os.path.commonpath([root, target]) != root:
        return None
    return path

def write_new_file(path, content):
    """Writes without ever overwriting: adds _2, _3... to the name. Returns the path used"""
    stem, extension = os.path.splitext(path)
    mode, encoding = ("xb", None) if isinstance(content, bytes) else ("x", "utf-8")
    number = 1
    while True:
        candidate = path if number == 1 else f"{stem}_{number}{extension}"
        try:
            with open(candidate, mode, encoding=encoding) as f:
                f.write(content)
            return candidate
        except FileExistsError:
            number += 1

class ScrapingTools:
    """Useful class containing the proxy stuff and others utilities"""
    def __init__(self, proxy_url):
        self.proxy_url = proxy_url
        self._robots_parsers = {}

    def client(self):
        """Every request of the scraper goes through the chosen proxy"""
        return httpx.AsyncClient(proxy = self.proxy_url, timeout = 10, follow_redirects = True)

    async def download_images(self, directory_name, img_tags, base_url):
        """Downloads all images found on the page"""
        directory_name = output_subdirectory(directory_name)
        if not directory_name:
            print("\n[-] Images need their own folder inside output/, nothing downloaded")
            return
        try:
            os.makedirs(directory_name, exist_ok=True)
        except OSError as e:
            print(f"\n[-] Could not create the image folder: {e}")
            return

        async with self.client() as client:
            for i, img in enumerate(tqdm(img_tags, desc = "Downloading the images...")):
                #saving image by image in the directory
                src = img.get('src')
                if not src:
                    continue

                try:
                    img_url = urljoin(base_url, src)
                    res = await client.get(img_url, timeout=5)
                    res.raise_for_status()
                    file_name = image_file_name(img_url, i)
                    path = write_new_file(os.path.join(directory_name, file_name), res.content)
                    tqdm.write(f"\n[+] Image saved: {os.path.basename(path)}")
                except Exception as e:
                    tqdm.write(f"\n[-] Could not download {src}: {e}")

    async def load_parser(self, robots_url):
        """Rp.read() tries to get the content without using the proxy, that's why this function exists"""
        if robots_url in self._robots_parsers:
            return self._robots_parsers[robots_url]

        rp = RobotFileParser()
        rp.set_url(robots_url)
        async with self.client() as client: #request with httpx and the proxy
            try:
                robots = await client.get(robots_url)
                status = robots.status_code
                if status == 200:
                    rp.parse(robots.text.splitlines())
                elif 400 <= status < 500 and status not in (401, 403):
                    rp.parse([]) #no robots.txt: everything is allowed
            except httpx.HTTPError as e:
                print(f"\n[-] Error, failed to load the robots.txt: {e}")

        #A parser that never parsed anything forbids everything, and we retry next time
        if rp.mtime():
            self._robots_parsers[robots_url] = rp
        return rp


    async def download_text(self, output, url):
        """Downloading the file"""
        output = output_path(output)
        async with self.client() as client:
            try:
                response = await client.get(url, timeout=10)
                if response.status_code == 200:
                    with open(output, 'w', encoding='utf-8') as f: #open and create the file
                        f.write(response.text)
                    print("\n[+] Text saved in:", output)
                    return True
                else:
                    print(f"\n[-] Impossible to save the text from {url} (HTTP status : {response.status_code} ")
                    return False
            except (httpx.HTTPError, OSError) as e:
                print(f"\n[-] Error in the downloading {url} : {e}")
                return False
            
    async def get_headers(self, url):
        """Get the headers of the HTTP request"""
        async with self.client() as client:
            try:
                response = await client.get(url, timeout = 5)
                if response.status_code == 200: 
                    #headers are printed later: same escape sequence risk as the page itself
                    response_h = httpx.Headers(
                        [(name, strip_control_chars(value)) for name, value in response.headers.multi_items()],
                        encoding=response.headers.encoding,
                    )
                    if response_h:
                        print("\n[+] Headers found") 
                        return response_h #headers found, returning them
                    else:
                        print("No headers found")
            except Exception as e:
                print(f"Error in downloading {url}: {e}")
                return False    


def display_images_src(img_tags):
    """Displays the source URLs of all images on the page."""
    imgs_list = []
    for img in tqdm(img_tags, desc = "Displaying the image's source..."):
        src = img.get('src')
        if src and not src.startswith('data:'): 
            tqdm.write(f"- Image: {src}") #displaying the image source
            imgs_list.append(src) #add the image to the list
    return imgs_list
    
def analyze_server_info(response_h):
    """Analyze all the data from the headers that can be useful"""
    #Not going to comment this code, it's pretty easy
    server_infos = {}
    server = response_h.get('Server')
    
    if server:
        print(f"\n[+] Server of the web page : {server}")
        server_infos['Server'] = server
    else:
        print("\n[-] No server found in the header")
        server_infos['Server'] = ["No server found"]
        
    powered_by = response_h.get('X-Powered-By')
    if powered_by:
        print(f"\n[+] This server is powered by : {powered_by}")
        server_infos['Powered by'] = [f"{powered_by}"]
    else:
        print("\n[-] No services found")
        server_infos['Powered by'] = ["None"]
        
    forwarded = response_h.get('X-Forwarded-For')
    if forwarded:
        print("\n[+] Forwarded")
        server_infos['Forwarded'] = [f"{forwarded}"]
    else:
        print("\n[-] Not forwarded")
        server_infos['Forwarded'] = ["None"]
        
    ETag = response_h.get('ETag')
    if ETag:
        print("\n[+] ETag found")
        server_infos['Etag'] = [f"{ETag}"]
    else:
        print("\n[-] No ETag found")
        server_infos['Etag'] = ["None"]
        
    cookies = response_h.get('Set-Cookie')
    if cookies:
        print(f"\n[+] Tracking cookies found: {cookies}")
        server_infos['Cookies'] = [f"{cookies}"]
    else:
        print("\n[-] No cookies found")
        server_infos['Cookies'] = ["None"]
        
    Accss_Cntrl_Al_Org = response_h.get('Access-Control-Allow-Origin')
    if Accss_Cntrl_Al_Org:
        print("\n[+] CORS policy found")
        server_infos["Access-Control-Allow-Origin"] = [f"{Accss_Cntrl_Al_Org}"]
    else:
        print("\n[-] No CORS policy found")
        server_infos["Access-Control-Allow-Origin"] = ["None"]
    return server_infos

def analyze_security_headers(response_h):
    """Analyze all the stuffs from the headers that can be useful for security informations"""
    #Not going to comment this code either
    secur_headers = {}
    
    HTTPS_pres = response_h.get('Strict-Transport-Security')
    if HTTPS_pres:
        print("\n[+] HTTPS is required for this web page")
        secur_headers["HTTPS requirement"] = True
    else:
        print("\n[-] HTTPS isn't required to access to this page")
        secur_headers["HTTPS requirement"] = False
        
    XSS_prot =  response_h.get('Content-Security-Policy')
    if XSS_prot:
        print("\n[+] Content-Security-Policy found for this page")
        secur_headers["Content-Security-Policy"] = True
    else:
        print("\n[-] No Content-Security-Policy found for this page")
        secur_headers["Content-Security-Policy"] = False
        
    clickJacking_prot = response_h.get('X-Frame-Options')
    if clickJacking_prot:
        print("\n[+] Protections against clickjacking found")
        secur_headers["X-Frame-Options"] = True
    else:
        print("\n[-] No clickjacking protections found")
        secur_headers["X-Frame-Options"] = False
        
    MIME_prot = response_h.get('X-Content-Type-Options')
    if MIME_prot:
        print("\n[+] Protections against MIME sniffing found")
        secur_headers["X-Content-Type-Options"] = True
    else:
        print("\n[-] No protections against MIME sniffing found")
        secur_headers["X-Content-Type-Options"] = False
        
    Authorization = response_h.get('Authorization')
    if Authorization:
        print(f"\n[+] Authorization found in the headers: {Authorization}")
        secur_headers["Authorization"] = [f"{Authorization}"]
    else:
        print("\n[-] No authorizations found in the headers")
        secur_headers["Authorization"] = ["No Authorization found"]
        
    cache = response_h.get('Cache-Control')
    if cache:
        print("\n[+] Cache-Control header found")
        secur_headers["Cache-Control"] = True
    else:
        print("\n[-] No Cache-Control header found")
        secur_headers["Cache-Control"] = False
    return secur_headers

def export_JSON(database, name):
    """Export all the infos in a JSON file wich can be sent to an AI using an API"""
    filename = output_path(name if name.endswith(".json") else f"{name}.json") #no double .json extension
    with open(filename, 'w', encoding='utf-8') as f:
        json.dump(database, f, indent=4, ensure_ascii=False) #saving the data
        print(f"\n Data successfully saved in : {filename}")


def site_type_detector2000(soup):
    """Can detect the type of site you're scrapping"""
    #I really like the name I gave to this function
    score = {
        "ecommerce" : 0,
        "blog_media" : 0,
        "corporate_showcase" : 0,
        "directory_listing" : 0
    }

    KEYWORDS_DICTIONARY = { #an entire dict with keyword to find wich type of site the user is scraping
        "ecommerce": [
            "cart", "shopping-cart", "minicart", "bag", "basket",
            "checkout", "add-to-cart", "buy-now", "purchase", "order", 
            "product-id", "sku", "price", "currency", "stock", "in-stock",
            "wishlist", "shipping", "billing", "my-account", "customer",
            "stripe", "paypal", "shopify", "woocommerce"
        ],
    
        "blog_media": [
            "blog", "article", "post", "news", "press",
            "author", "writer", "byline", "published-at", "datepublished",
            "reading-time", "min-read", "read-time",
            "category", "tag", "comments", "newsletter", "subscribe",
            "feed", "rss", "headline", "editorial"
        ],
    
        "corporate_showcase": [
            "about-us", "about", "our-team", "who-we-are", "company",
            "services", "solutions", "features", "what-we-do", "portfolio",
            "contact", "get-in-touch", "contact-form", "request-quote", "cta",
            "testimonials", "case-studies", "clients", "careers", "hiring",
            "privacy-policy", "terms-of-service", "legal"
        ],
    
        "directory_listing": [
            "search", "find", "explore", "browse",
            "listing", "listings", "item", "card",
            "filter", "filters", "sorting", "refine",
            "jobs", "apply", "vacancy",
            "property", "estate", "rent", "sale", "location", "map",
            "pagination", "next-page", "load-more"
        ]
    }

    html = str(soup)
    for site_type, patterns in KEYWORDS_DICTIONARY.items():
        for pattern in patterns:
            #whole words only, so "post" doesn't match "postcss"
            if re.search(rf"\b{re.escape(pattern)}\b", html, re.IGNORECASE):
                score[site_type] += 1

    type_detected = max(score, key=score.get)

    if score[type_detected] == 0:
        tqdm.write("\n[-] We couldn't find what type of site is this one")
    else:
        tqdm.write(f"\n[+] This site is probably a {type_detected}")
        return type_detected

def find_file():
    """Search for the file with the path given by the user"""
    path = input("\n[?] Enter the path of your JSON file configurating your proxy")
    try:
        with open(path, 'r', encoding = 'utf-8') as file:
            dict = json.load(file) #loading the file directly converted into a dict
            return dict
    except FileNotFoundError:
        print(f"\n[-] Error, the file located at {path} isn't found")
        return False
    except PermissionError:
        print("\n[-] Error, we don't have the perms to read this file")
        return False
    except (OSError, ValueError) as e:
        print(f"\n[-] Error, the file located at {path} isn't a valid JSON file: {e}")
        return False
    

