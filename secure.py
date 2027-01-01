"""The encrypted connection. The iPad opens LaPad's page from GitHub over https, and that page connects straight to
this laptop with WebTransport, which is QUIC with TLS 1.3.

The laptop makes a new certificate each time LaPad starts, or once a week if it remembers a device, see memory.py. Its
fingerprint is in the QR code, and the iPad accepts no other certificate, so nobody on the Wi-Fi can read the connection or pretend to be the laptop. The picture and the
Pencil never pass through GitHub, and what is in the QR code is not sent there.
"""
import asyncio, base64, datetime, hashlib, json, struct, sys

from aiohttp import WSMessage, WSMsgType
from aioquic.asyncio import QuicConnectionProtocol, serve
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived, WebTransportStreamDataReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated, ProtocolNegotiated, StreamReset
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

SITE = "https://saneroad-riri.github.io"  # the only website whose page may connect
PAGE = SITE + "/lapad/ipad.html"
MAX_MESSAGE = 4096  # bytes in one message from the iPad
MAX_SOUND = 40000   # bytes of sound on the way to the iPad, 0.2 seconds; what doesn't fit is left out
MAX_QUEUE = 1000    # messages from the iPad that may wait to be read
HEARTBEAT = 5       # seconds between checks that the iPad is still there


class Certificate:
    """Made on this laptop. Browsers want it to be valid for at most 14 days. One that is made for later has
    the moment it is to be used from in made."""

    def __init__(self, made=None, saved=None):
        if saved:
            self.key = serialization.load_pem_private_key(saved["key"].encode(), None)
            self.cert = x509.load_pem_x509_certificate(saved["cert"].encode())
            self.made = self.cert.not_valid_before_utc + datetime.timedelta(days=2)
        else:
            self._make(made or datetime.datetime.now(datetime.timezone.utc))
        self.ends = self.made + datetime.timedelta(days=11)
        print_ = hashlib.sha256(self.cert.public_bytes(serialization.Encoding.DER)).digest()
        self.fingerprint = base64.urlsafe_b64encode(print_).decode().rstrip("=")

    def _make(self, made):
        self.key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LaPad")])
        self.made = made.replace(microsecond=0)
        day = datetime.timedelta(days=1)  # room on both sides, in case a clock is wrong
        self.cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(self.key.public_key())
                     .serial_number(x509.random_serial_number())
                     .not_valid_before(self.made - 2 * day).not_valid_after(self.made + 11 * day)
                     .add_extension(x509.SubjectAlternativeName([x509.DNSName("lapad.invalid")]), False)
                     .sign(self.key, hashes.SHA256()))

    def following(self):
        """The one to use a week later."""
        return Certificate(self.made + datetime.timedelta(days=7))

    def saved(self):
        text = serialization.Encoding.PEM
        return {"cert": self.cert.public_bytes(text).decode(),
                "key": self.key.private_bytes(text, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}

    @property
    def old(self):
        return datetime.datetime.now(datetime.timezone.utc) - self.made > datetime.timedelta(days=5)


class Http3(H3Connection):
    def _get_local_settings(self):
        # Safari looks for the newer names of "one WebTransport session is welcome", which aioquic doesn't send
        return super()._get_local_settings() | {0x14E9CD29: 1, 0xC671706A: 1}


class Socket:
    """One iPad. It works like aiohttp's WebSocketResponse, so the rest of LaPad doesn't care which one it has.
    Each message is its length in 4 bytes and then its content. Those to the iPad start with 0 for text, 1 for a picture."""

    def __init__(self, protocol, session):
        self.protocol, self.session = protocol, session
        self.sound = None  # the stream for the laptop's sound, once there is any
        self.stream, self.data, self.queue, self.closed = None, b"", asyncio.Queue(), False
        self.opened = asyncio.Event()  # the iPad opens the one stream that both sides use

    def feed(self, stream, data, ended):
        if self.closed or self.stream not in (None, stream):
            return
        self.stream = stream
        self.opened.set()
        self.data += data
        while len(self.data) >= 4:
            size = struct.unpack(">I", self.data[:4])[0]
            if size > MAX_MESSAGE or self.queue.qsize() > MAX_QUEUE:
                return self.drop()
            if len(self.data) < 4 + size:
                break
            try:
                text = self.data[4:4 + size].decode()
            except UnicodeDecodeError:
                return self.drop()
            self.data = self.data[4 + size:]
            self.queue.put_nowait(WSMessage(WSMsgType.TEXT, text, None))
        if ended:
            self.gone()

    def gone(self):
        """Nothing more will come, so whoever is waiting for a message hears that."""
        if not self.closed:
            self.closed = True
            self.opened.set()
            self.queue.put_nowait(WSMessage(WSMsgType.CLOSED, None, None))

    def drop(self):
        self.gone()
        self.protocol.close()

    async def receive(self):
        if self.closed and self.queue.empty():
            return WSMessage(WSMsgType.CLOSED, None, None)
        return await self.queue.get()

    async def receive_json(self, timeout):
        message = await asyncio.wait_for(self.receive(), timeout)
        if message.type != WSMsgType.TEXT:
            raise ConnectionError
        return json.loads(message.data)

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.receive()
        if message.type == WSMsgType.CLOSED:
            raise StopAsyncIteration
        return message

    async def send_json(self, content):
        self._send(b"\0" + json.dumps(content).encode())

    async def send_bytes(self, content):
        self._send(b"\1" + content)

    async def send_sound(self, content):
        """On a stream of its own, so it doesn't wait behind a picture. All pieces have the same size, so none is needed."""
        if self.closed:
            raise ConnectionResetError("The iPad left")
        quic = self.protocol._quic
        if self.sound is None:
            self.sound = self.protocol.http.create_webtransport_stream(self.session, is_unidirectional=True)
        sender = quic._streams[self.sound].sender
        if sender._buffer_stop - sender._buffer_start < MAX_SOUND:
            quic.send_stream_data(self.sound, content)
            self.protocol.transmit()

    def _send(self, content):
        if self.closed or self.stream is None:
            raise ConnectionResetError("The iPad left")
        self.protocol._quic.send_stream_data(self.stream, struct.pack(">I", len(content)) + content)
        self.protocol.transmit()

    async def close(self):
        if self.closed:
            return
        self.gone()
        if self.stream is not None:  # the last message still has to arrive, so the connection itself ends a bit later
            self.protocol._quic.send_stream_data(self.stream, b"", end_stream=True)
            self.protocol.transmit()
        asyncio.get_running_loop().call_later(1, self.protocol.close)


class Protocol(QuicConnectionProtocol):
    app = None  # set by start()

    def __init__(self, *args, **more):
        super().__init__(*args, **more)
        self.http = self.socket = self.task = self.who = None
        self.heard = 0.0  # when the iPad last sent anything

    def datagram_received(self, data, addr):
        self.who, self.heard = self.who or addr[0], asyncio.get_running_loop().time()
        super().datagram_received(data, addr)

    def quic_event_received(self, event):
        if isinstance(event, ProtocolNegotiated):
            self.http = Http3(self._quic, enable_webtransport=True)
        if isinstance(event, ConnectionTerminated) and self.socket:
            self.socket.gone()
        if isinstance(event, StreamReset) and self.socket and event.stream_id in (self.socket.session, self.socket.stream):
            self.socket.drop()
        for part in self.http.handle_event(event) if self.http else ():
            if isinstance(part, HeadersReceived):
                self.asked(part.stream_id, dict(part.headers))
            elif isinstance(part, WebTransportStreamDataReceived):
                if self.socket and part.session_id == self.socket.session:
                    self.socket.feed(part.stream_id, part.data, part.stream_ended)
            elif isinstance(part, DataReceived) and part.stream_ended and self.socket \
                    and part.stream_id == self.socket.session:
                self.socket.drop()  # the page closed the connection

    def asked(self, stream, headers):
        if headers.get(b":method") != b"CONNECT" or headers.get(b":protocol") != b"webtransport" \
                or headers.get(b":path") != b"/lapad" or headers.get(b"origin") != SITE.encode():
            answer = b"403"
        elif self.socket or self.app.locked or self.app.full:
            answer = b"503"
        else:
            answer = b"200"
        self.http.send_headers(stream, [(b":status", answer)], end_stream=answer != b"200")
        if answer == b"200":
            self.socket = Socket(self, stream)
            self.app.waiting += 1  # counted before anything else can happen
            self.task = asyncio.ensure_future(self.serve())
        self.transmit()

    async def serve(self):
        beat = asyncio.ensure_future(self.heartbeat())
        try:
            try:
                await asyncio.wait_for(self.socket.opened.wait(), 10)
            except asyncio.TimeoutError:
                self.app.waiting -= 1
                return
            await self.app.talk(self.socket, self.who)
        finally:
            beat.cancel()
            await self.socket.close()

    async def heartbeat(self):
        clock = asyncio.get_running_loop().time
        while clock() - self.heard < 2 * HEARTBEAT:
            self._quic.send_ping(0)  # any answer counts, and arrives in datagram_received
            self.transmit()
            await asyncio.sleep(HEARTBEAT)
        self.socket.drop()


def quick_timers():
    """Windows rounds short waits up to 16 ms, more so for a minimized window, which would slow the pictures down."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes as w

    class Throttling(ctypes.Structure):
        _fields_ = [("version", w.ULONG), ("control", w.ULONG), ("state", w.ULONG)]

    try:
        ctypes.WinDLL("winmm").timeBeginPeriod(1)
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = w.HANDLE
        kernel.SetProcessInformation.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD)
        wish = Throttling(1, 0x4, 0)  # 0x4: don't ignore the timer asked for above
        kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4, ctypes.byref(wish), ctypes.sizeof(wish))
    except (OSError, AttributeError):
        pass  # an older Windows; it works, maybe a little slower


async def start(app, ip, port):
    """Listen for the iPad. Closing what this returns stops it."""
    quick_timers()
    settings = QuicConfiguration(is_client=False, alpn_protocols=["h3"], max_datagram_frame_size=65536, idle_timeout=30,
                                 max_data=65536, max_stream_data=65536)

    def renew(certificate):
        settings.certificate, settings.private_key = certificate.cert, certificate.key

    renew(app.certificate)
    app.renewed = renew
    return await serve(ip, port, configuration=settings,
                       create_protocol=type("LaPadProtocol", (Protocol,), {"app": app}))
