import asyncio
import logging
import threading
from . import rsconfig
from .rsconfig import rs_log, SyncStatus


class Broker(threading.Thread):
    """
    Broker acts as the main TCP server that listens for incoming debugger
    connections for a single client.
    """

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self.host = rsconfig.HOST
        self.port = rsconfig.PORT
        self.server = None
        self.loop = None
        self.writer = None

    async def handle_client(self, reader, writer):
        """
        Coroutine that is called whenever a new TCP client connects.

        Args:
            reader: The asyncio reader object for the client.
            writer: The asyncio writer object for the client.
        """
        peer = writer.get_extra_info("peername")
        rs_log(f"Accepted connection from {peer}")
        self.writer = writer
        buffer = bytearray()

        try:
            while True:
                data = await reader.read(1024)
                if not data:
                    break
                buffer.extend(data)

                while b"\n" in buffer:
                    request_bytes, buffer = buffer.split(b"\n", 1)
                    request_str = request_bytes.decode("utf-8").strip()
                    if request_str:
                        self.plugin.dbg_request_handler.parse(self, request_str)

        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:
            rs_log(f"Error handling connection from {peer}: {e}", logging.ERROR)
        finally:
            rs_log(f"Connection from {peer} closed.")
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

            self.writer = None

            self.plugin.reset_connection_state()

    def run(self):
        """
        Starts the asyncio event loop and the TCP server.
        """
        try:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)

            self.server = self.loop.run_until_complete(
                asyncio.start_server(self.handle_client, self.host, self.port)
            )

            addr = self.server.sockets[0].getsockname()
            rs_log(f"Serving on {addr}")
            self.plugin.update_active_widget(SyncStatus.ENABLED)
            self.loop.run_forever()
        except Exception as e:
            rs_log(f"Failed to start broker: {e}", logging.ERROR)
        finally:
            if self.server:
                self.server.close()
                if self.loop.is_running():
                    self.loop.run_until_complete(self.server.wait_closed())
            if self.loop.is_running():
                self.loop.close()
            rs_log("Broker thread stopped.")

    def stop(self):
        """
        Stops the asyncio event loop and shuts down the server.
        """
        if not self.loop or not self.loop.is_running():
            return

        rs_log("Stopping broker thread...")

        def shutdown_sequence():
            tasks = [
                t
                for t in asyncio.all_tasks(loop=self.loop)
                if t is not asyncio.current_task()
            ]
            for task in tasks:
                task.cancel()

            self.loop.stop()

        self.loop.call_soon_threadsafe(shutdown_sequence)

    def send(self, data):
        """
        Sends data to the currently connected client, if any.
        """
        if not self.writer:
            rs_log("Cannot send data: no active connection.", logging.WARNING)
        self.writer.write(data)
