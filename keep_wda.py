# Copyright (c) 2026 the Tumaloop authors. Licensed under the Business Source License 1.1: see LICENSE.
# Starts the WebDriverAgent automation app on the iPhone and keeps it running.
# Restarts it if it stops (phone unplugged, app crashed, etc.).
import asyncio, logging, sys, time

from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
from pymobiledevice3.services.dvt.testmanaged.xcuitest import TestConfig, XCUITestService
from pymobiledevice3.services.installation_proxy import InstallationProxyService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("keep_wda")


async def find_runner(rsd) -> str:
    async with InstallationProxyService(lockdown=rsd) as ip:
        apps = await ip.get_apps(application_type="User")
    for bid in apps:
        if "WebDriverAgentRunner" in bid or bid.endswith(".xctrunner"):
            return bid
    raise RuntimeError("WebDriverAgent is not installed on the phone")


async def run_once() -> None:
    async with UserspaceRsdTunnel() as rsd:
        bundle = await find_runner(rsd)
        log.info("starting %s", bundle)
        cfg = await TestConfig.create_for(rsd, runner_bundle_id=bundle)
        await XCUITestService(rsd).run(cfg)


def main() -> None:
    while True:
        try:
            asyncio.run(run_once())
            log.warning("runner exited")
        except Exception as e:  # keep trying forever
            log.error("runner failed: %r", e)
        time.sleep(5)


if __name__ == "__main__":
    main()
