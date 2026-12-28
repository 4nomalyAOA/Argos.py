import argparse
import asyncio
import sys
import os

# Add the 'src' directory to the path so it can find the other scripts
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))
import AI_analyzer
import scraper


def main():
    # Defining command line arguments
    parser = argparse.ArgumentParser(description="Argos OSINT Scraper")

    parser.add_argument(
        "-u", "--url", required=True, help="URL to scrape (e.g.: https://example.com)"
    )

    parser.add_argument(
        "-d",
        "--depth",
        type=int,
        default=10,
        help="Max new URLs queued from each page and from its sitemap (default: 10)",
    )

    parser.add_argument(
        "--ai_model",
        choices=[name.lower() for name in AI_analyzer.AI_INFOS],
        help="LLM model to export and analyze the JSON file",
    )

    parser.add_argument(
        "--tor", action="store_true", help="Enable Tor circuit rotation and tor proxy"
    )

    parser.add_argument(
        "--proxy", action="store_true", help="Use your own proxy for anonymity"
    )

    parser.add_argument(
        "-j",
        "--json",
        default="argos_report.json",
        help="Filename to save the JSON report",
    )

    parser.add_argument(
        "-i", "--images", help="Your choice about saving the images found on the page"
    )

    args = parser.parse_args()
    print("[*] Starting Argos.py...")
    print(f"[*] Target: {args.url}")

    # Launching the scraper
    try:
        success = asyncio.run(scraper.main(args))
    except KeyboardInterrupt:
        sys.exit("[-] Stopped with Ctrl+C")

    if not success:
        sys.exit("[-] Argos scan finished with errors")
    print("[+] Argos scan completed successfully!")


if __name__ == "__main__":
    main()
