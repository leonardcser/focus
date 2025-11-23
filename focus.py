import argparse
import atexit
import contextlib
import logging
import os
import socket
import subprocess
import sys
import tempfile
import time

import applescript
import setproctitle
import yaml

logger = logging.getLogger(__name__)

PFCTL_ANCHOR = "focus_block"


def expand_urls(urls: list[str]) -> list[str]:
    """Expand URLs to include both www and non-www versions."""
    expanded = []
    for url in urls:
        # Always include the original URL
        expanded.append(url)
        # Add www version if it doesn't already have it
        if not url.startswith("www."):
            expanded.append(f"www.{url}")
    return expanded


def resolve_to_ips(domains: list[str]) -> set[str]:
    """Resolve domain names to IP addresses."""
    ips = set()
    for domain in domains:
        try:
            # Get all IP addresses for the domain
            result = socket.getaddrinfo(domain, None)
            for item in result:
                ip = item[4][0]
                # Filter out IPv6 addresses and localhost
                if isinstance(ip, str) and ":" not in ip and not ip.startswith("127."):
                    ips.add(ip)
        except socket.gaierror:
            # Domain resolution failed, skip
            pass
    return ips


def create_pfctl_rules(ips: set[str]) -> str:
    """Create pfctl rules file content to block IPs."""
    rules = []
    for ip in ips:
        rules.append(f"block drop quick from any to {ip}")
        rules.append(f"block drop quick from {ip} to any")
    return "\n".join(rules) + "\n"


def enable_pfctl_blocking(ips: set[str]) -> None:
    """Enable pfctl blocking for the given IPs."""
    if not ips:
        return

    # Create temporary rules file
    rules_content = create_pfctl_rules(ips)
    with tempfile.NamedTemporaryFile(
        mode="w", delete=False, suffix=".rules"
    ) as f:
        f.write(rules_content)
        rules_file = f.name

    try:
        # Load the rules into pfctl
        result = subprocess.run(
            ["pfctl", "-a", PFCTL_ANCHOR, "-f", rules_file],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            logger.error("Error loading pfctl rules:")
            logger.error(f"stdout: {result.stdout}")
            logger.error(f"stderr: {result.stderr}")
            logger.error("Rules content:")
            logger.error(rules_content)
            sys.exit(1)

        # Enable pfctl if not already enabled
        subprocess.run(
            ["pfctl", "-e"],
            check=False,  # Don't fail if already enabled
            capture_output=True,
        )
    finally:
        # Clean up temporary file
        os.unlink(rules_file)


def disable_pfctl_blocking() -> None:
    """Disable pfctl blocking by flushing the anchor."""
    subprocess.run(
        ["pfctl", "-a", PFCTL_ANCHOR, "-F", "all"],
        check=False,
        capture_output=True,
    )


def check_pfctl_active() -> bool:
    """Check if pfctl rules are still active."""
    result = subprocess.run(
        ["pfctl", "-a", PFCTL_ANCHOR, "-s", "rules"],
        capture_output=True,
        text=True,
        check=False,
    )
    # If there are rules, the output will be non-empty
    return bool(result.stdout.strip())


def check_permissions() -> None:
    """Check if the script is running with necessary privileges."""
    try:
        # Test if we can run pfctl (requires root)
        result = subprocess.run(
            ["pfctl", "-s", "info"], capture_output=True, check=False
        )
        if result.returncode != 0:
            raise PermissionError()
    except (PermissionError, FileNotFoundError):
        logger.error(
            "Permission denied: This script needs to use pfctl (packet filter)"
        )
        logger.error("Please run with sudo:")
        logger.error(f"  sudo uv run focus.py {' '.join(sys.argv[1:])}")
        sys.exit(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Focus on work.")
    # add agument for duration - integer >= 1
    parser.add_argument(
        "duration", type=int, help="Duration of focus session in minutes."
    )
    parser.add_argument(
        "--hard",
        action="store_true",
        help="Enable hard mode: suppress keyboard interrupts, quit Activity Monitor, and hide process name.",
    )
    args = parser.parse_args(sys.argv[1:])
    # validate duration
    if args.duration < 1:
        raise argparse.ArgumentTypeError("Duration must be >= 1.")

    return args


def quit_app(app_name: str) -> None:
    script = f"""if application "{app_name}" is running then
    quit application "{app_name}"
end if"""
    applescript.AppleScript(script).run()


def set_app_visibility(app_name: str, visible: bool) -> None:
    script = f"""if application "{app_name}" is running then
    tell application "System Events" to set visible of process "{app_name}" to {str(visible).lower()}
end if"""  # noqa: E501
    applescript.AppleScript(script).run()


def send_notification(title: str, message: str) -> None:
    """Send a macOS system notification."""
    script = f'display notification "{message}" with title "{title}"'
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def on_exit(config) -> None:
    for app in config["blocked_apps"]:
        set_app_visibility(app, True)
    disable_pfctl_blocking()
    logger.info("Focus session complete.")
    send_notification("Focus Session", "Focus session complete!")


def main() -> None:
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler()],
    )

    args = parse_args()

    # Set invisible process name only in hard mode
    if args.hard:
        setproctitle.setproctitle(" ")

    # Check if running with sudo
    check_permissions()

    config = {}
    with open("config.yaml", "r") as f:
        config = yaml.load(f, Loader=yaml.FullLoader)
    atexit.register(on_exit, config=config)

    # Expand URLs to include both www and non-www versions
    expanded_urls = expand_urls(config["blocked_urls"])

    # Resolve domains to IP addresses
    logger.info("Resolving blocked domains to IP addresses...")
    blocked_ips = resolve_to_ips(expanded_urls)
    logger.info(f"Blocking {len(blocked_ips)} IP addresses")

    # Enable pfctl blocking
    enable_pfctl_blocking(blocked_ips)

    total_seconds = args.duration * 60

    mode_str = " (hard mode)" if args.hard else ""
    logger.info(
        f"Starting focus session for {args.duration} "
        f"minute{'' if args.duration == 1 else 's'}{mode_str}."
    )

    # Send notification
    duration_text = f"{args.duration} minute{'' if args.duration == 1 else 's'}"
    send_notification(
        "Focus Session",
        f"Starting {duration_text} focus session{mode_str}"
    )

    # Custom format function for time display
    def format_time(seconds):
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        return f"{hours:02d}:{minutes:02d}"

    start_time = time.perf_counter()
    last_update = 0

    while True:
        # Conditionally suppress KeyboardInterrupt only in hard mode
        if args.hard:
            with contextlib.suppress(KeyboardInterrupt):
                quit_app("Activity Monitor")
                for app in config["blocked_apps"]:
                    set_app_visibility(app, False)

                # Monitor firewall and restore if disabled (silently)
                if not check_pfctl_active():
                    enable_pfctl_blocking(blocked_ips)

                elapsed_seconds = int(time.perf_counter() - start_time)

                # Log elapsed/total time every minute
                elapsed_minutes = elapsed_seconds // 60
                if elapsed_minutes > last_update:
                    logger.info(
                        f"Time: {format_time(elapsed_seconds)}/{format_time(total_seconds)}"
                    )
                    last_update = elapsed_minutes

                time.sleep(1)

                if elapsed_seconds >= total_seconds:
                    break
        else:
            for app in config["blocked_apps"]:
                set_app_visibility(app, False)

            # Monitor firewall and restore if disabled (silently)
            if not check_pfctl_active():
                enable_pfctl_blocking(blocked_ips)

            elapsed_seconds = int(time.perf_counter() - start_time)

            # Log elapsed/total time every minute
            elapsed_minutes = elapsed_seconds // 60
            if elapsed_minutes > last_update:
                logger.info(
                    f"Time: {format_time(elapsed_seconds)}/{format_time(total_seconds)}"
                )
                last_update = elapsed_minutes

            time.sleep(1)

            if elapsed_seconds >= total_seconds:
                break


if __name__ == "__main__":
    main()
