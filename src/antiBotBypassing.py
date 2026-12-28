import stem.process
from stem.control import Controller
from stem.control import Signal
from babel import Locale, UnknownLocaleError
import httpx
from camoufox.async_api import AsyncCamoufox as camoufox
from tools import output_path, parse_html, strip_control_chars
import os
import random
import asyncio
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#matched inside the page title: full sentences only, so a normal page about captchas isn't caught
BLOCKED_TITLES = (
    "just a moment", "attention required", "access denied",
    "checking your browser", "verifying you are human", "verify you are human",
    "are you a robot", "are you human", "robot check", "bot verification",
    "security check", "pardon our interruption", "ddos-guard",
    #Cloudflare translates its title into the browser's language
    "un instant…", "un momento…", "nur einen moment",
)
BLOCKED_STATUS = (403, 429, 503)
CHALLENGE_SELECTOR = "#challenge-running, #cf-challenge-running, .cf-browser-verification, form#captcha-form"
CAPTCHA_WIDGET_SELECTOR = 'iframe[src*="hcaptcha.com"], iframe[src*="recaptcha"]'

_tor_controller = None #control connection reused for every IP rotation

def tor_proxy():
    """Creating a Tor proxy so anti-bot programms don't spot your ip as sus"""
    config = {
        "SocksPort": "9050", #port for the proxy
        "ControlPort": "9051",  #port for the control of the proxy
        "CookieAuthentication": "1" #otherwise any local program could control Tor
    }
    try:
        
            tor_process = stem.process.launch_tor_with_config(config, take_ownership=True)
            print("\n[+] Tor connected to network") #Hopefully
            return tor_process
    except Exception as e:
        print(f"\n[-] Error during initializing the process: {e}")

async def is_tor(proxy_url):
    """Asks the Tor project whether the traffic going through proxy_url comes out of Tor"""
    try:
        async with httpx.AsyncClient(proxy = proxy_url, timeout=20) as client:
            response = await client.get('https://check.torproject.org/api/ip')
            return response.json().get('IsTor') is True
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        print(f"\n[-] Could not check the Tor connection: {e}")
        return False

def valid_timezone(name):
    """The name comes from the network, and the browser refuses to start with an unknown one"""
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):
        return False

async def localizer(proxy_url):
    """Getting some informations so the navigation context of navigation makes sense with the location of the IP"""
    infos = {'locale': 'en-US', 'timezone': 'UTC'}
    country_code = None

    async with httpx.AsyncClient(proxy = proxy_url, timeout=10) as client:
        try:
            #asked through the proxy, ip-api describes the exit IP (the free plan is HTTP only)
            response = await client.get('http://ip-api.com/json/')
            location = response.json()
            country_code = location.get('countryCode')
            infos['country'] = location.get('country')
            infos['city'] = location.get('city')
            if valid_timezone(location.get('timezone')):
                infos['timezone'] = location['timezone']
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            print(f"\n[-] Error getting IP location: {e}")

    if country_code:
        try:
            lang = Locale.parse(f"und_{country_code}").language #Getting the main language of the country
            infos['locale'] = f"{lang}-{country_code}"
        except (UnknownLocaleError, ValueError, TypeError) as e:
            print(f"\n[-] No locale for {country_code}, keeping the default one: {e}")
    return infos


def playwright_proxy(proxy_url):
    """Playwright wants the credentials apart from the server address, and no socks5h"""
    parts = urlsplit(proxy_url)
    scheme = "socks5" if parts.scheme == "socks5h" else parts.scheme
    proxy = {"server": f"{scheme}://{parts.netloc.rsplit('@', 1)[-1]}"}
    if parts.username:
        proxy["username"] = unquote(parts.username)
        proxy["password"] = unquote(parts.password or "")
    return proxy


async def camoufox_bypassing(url, infos, proxy_url):
    """Create a navigator so anti-bots systems don't spot you"""
    
    #one cookie jar per site, so sessions are never shared between targets
    storage_file = output_path(f"session_{urlsplit(url).hostname}.json")
    storage_arg = storage_file if os.path.exists(storage_file) else None

    context_options = { #context of navigation
        "viewport": {"width": 1920, "height": 1080}, 
        "locale": infos['locale'],
        "timezone_id": infos['timezone'],
        "proxy": playwright_proxy(proxy_url)
    }

        
    if storage_arg:
        context_options['storage_state'] = storage_arg
        
    async with camoufox(headless = True, block_webrtc = True) as browser:    
        context = await browser.new_context(**context_options)
        page = await context.new_page()
        soup = None
        #a JavaScript challenge answers 403/503 then reloads: only the last status counts
        statuses = []
        def remember_status(res):
            if res.request.is_navigation_request() and res.frame == page.main_frame:
                statuses.append(res.status)
        page.on("response", remember_status)
        try:
            response = await page.goto(url, timeout=30000)
            await asyncio.sleep(random.uniform(2, 5))
            if await find_captcha(page, response):
                #The following code is just used to open the browser so the user solves the the captcha, then the browser is re-opened in invisible mode 
                await browser.close()
                
                async with camoufox(headless = False, block_webrtc = True) as browser:
                    context = await browser.new_context(**context_options) #re-creating the context
                    
                    page = await context.new_page()
                    await page.goto(url, timeout = 30000)
                    
                    input("\n[+] Solve the CAPTCHA, when you have finished, just press enter")
                    await asyncio.sleep(random.uniform(2, 5))
                    await page.wait_for_load_state('load', timeout = 10000)

                    html_content = await page.content()
                    title = await page.title()
                    
                    if is_blocked_title(title):
                        print("\n[-] The page is still blocked")
                    else:
                        print(f"\n[+] Page title: {strip_control_chars(title)}")
                        soup = parse_html(html_content)

                        await context.storage_state(path=storage_file) #saving the data
                    
            elif statuses and statuses[-1] >= 400: #an error page isn't the page we asked for
                print(f"\n[-] The server answered {statuses[-1]}")
            else:                
                html_content = await page.content()
                title = await page.title()
            
                print(f"\n[+] Page title: {strip_control_chars(title)}")
                soup = parse_html(html_content)
        
        except Exception as e:
            print(f"\n[-] Error during getting the HTML content: {e}")
            
        finally:
            try:
                await browser.close()
            except Exception:
                pass
        return soup

    
async def change_ip():
    """Requests a new Tor circuit to rotate the exit IP"""
    global _tor_controller
    try:
        #The connection stays open on purpose: Tor was launched with take_ownership,
        #so it shuts down as soon as the controller that authenticated disconnects
        if _tor_controller is None or not _tor_controller.is_alive():
            _tor_controller = Controller.from_port(port=9051)
            _tor_controller.authenticate()
        _tor_controller.signal(Signal.NEWNYM)
        print("\n[+] IP switched successfully (New Tor Circuit)")
    except Exception as e:
        print(f"\n[-] Error, couldn't change the IP: {e}")


def is_blocked_title(title):
    return any(word in title.lower() for word in BLOCKED_TITLES)


async def find_captcha(page, response):
    """Search for a page blocked by a captcha, not just a page that embeds one in a form"""
    blocked = is_blocked_title(await page.title())
    blocked = blocked or await page.query_selector(CHALLENGE_SELECTOR) is not None

    if not blocked and response and response.status in BLOCKED_STATUS:
        blocked = await page.query_selector(CAPTCHA_WIDGET_SELECTOR) is not None

    if blocked:
        print("\n[+] Captcha probably found")
    return blocked
