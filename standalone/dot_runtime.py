"""Run inside the Dot's private Alpine root. No host shell or file tools."""
import os
import sys
from pathlib import Path


def drop_privileges():
    os.umask(0o077)
    os.setgroups([3003])  # Android kernel inet group
    os.setgid(23170)
    os.setuid(23170)
    os.chdir("/var/lib/musegadget")


def controls():
    from musegadget import commands, config
    from musegadget.executor import Account, Executor, error

    class DotOnly(Executor):
        def specs(self, **kwargs):
            registered = super().specs(**kwargs)
            return {name: registered[name] for name in self.drop_ins}

        def run(self, command, params, timeout_ms=None, **kwargs):
            if command not in self.drop_ins:
                return error("Only local Dot controls are available")
            return super().run(command, params, timeout_ms, **kwargs)

    allowed = {"dot.alarm", "dot.cancel", "dot.timer", "dot.volume", "dot.list"}
    tools = commands.load(config.commands_dir())
    if {tool.name for tool in tools} != allowed:
        raise RuntimeError("Dot command definitions incomplete")
    return DotOnly(Account.current(), tools)


def main(mode):
    drop_privileges()
    import logging
    from musegadget import config, identity, tls
    from musegadget.service import run_service
    import dot_audio
    logging.basicConfig(level=logging.ERROR)
    tls.client_context()
    if mode == "check":
        import socket
        socket.getaddrinfo("gadgets.muse.ai", 443)
        executor = controls()
        assert len(executor.specs()) == 5
        assert not executor.run("system.run", {})["ok"]
        result = executor.run("dot.list", {})
        if not result["ok"]:
            raise RuntimeError(result["error"])
        print("SDK imports, TLS, DNS, scheduler and restricted commands OK",
              result["payload"]["clock_valid"])
        return
    if mode == "voice":
        dot_audio.serve(Path("/etc/voice.key").read_bytes().strip())
    elif mode == "link":
        run_service(identity.load_or_create(), controls(), config.sdk_token())
    else:
        raise ValueError("Unknown mode")


if __name__ == "__main__":
    main(sys.argv[1])
