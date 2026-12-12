"""
bambu_ftp.py
Immagine del piatto letta dal file .3mf che sta sulla stampante (scheda SD o
chiavetta), via FTPS in rete locale. Serve per le stampe avviate dal display:
nel cloud non hanno un lavoro, quindi nemmeno un'immagine.
"""
from __future__ import annotations

import ftplib
import re
import socket
import ssl
from typing import Optional

_PORT = 990
_USER = "bblp"
_FOLDERS = ("/", "/cache/")   # chiavetta della P3C, /cache sulla scheda SD della A1
_MAX_BYTES = 4 * 1024 * 1024  # la A1 manda circa 230 KB/s; le immagini stanno all'inizio

_PNG_START = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"IEND\xaeB`\x82"
# Voce dello zip: intestazione di 30 byte (gli ultimi 2 = lunghezza del campo extra) + nome
_ENTRY = re.compile(rb"PK\x03\x04.{24}(..)Metadata/plate_(\d+)\.(png|gcode)", re.S)


class _ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS cifrato dal primo byte (porta 990), con la stessa sessione TLS anche
    per i dati: ftplib da solo non fa né l'uno né l'altro."""

    def connect(self, host, port=_PORT, timeout=10):
        self.host, self.port, self.timeout = host, port, timeout
        raw = socket.create_connection((host, port), timeout)
        self.af = raw.family
        self.sock = self.context.wrap_socket(raw, server_hostname=host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size

    def list_files(self, folder: str) -> list[str]:
        data = b""
        # Niente unwrap() alla fine: la A1 non risponde e la lettura si blocca
        with self.transfercmd("LIST " + folder) as conn:
            while chunk := conn.recv(65536):
                data += chunk
        self.voidresp()
        rows = (line.split(None, 8) for line in data.decode("utf-8", "replace").splitlines())
        return [row[8] for row in rows if len(row) == 9]


def _stem(name: str) -> str:
    return re.sub(r"(\.gcode)?(\.3mf)?$", "", name.strip(), flags=re.I).casefold()


def plate_image(data: bytes, plate: int = 0) -> Optional[bytes]:
    """Immagine del piatto dai primi byte di un .3mf. Il file contiene le immagini
    di tutti i piatti del progetto ma il gcode solo di quelli inviati, in ordine:
    il piatto giusto è quello del primo gcode, o uno successivo se lo dice la
    stampante ('plate'). Un numero più basso non può essere nel file: si ignora."""
    images: dict[int, bytes] = {}
    first_gcode = 0
    for m in _ENTRY.finditer(data):
        number = int(m[2])
        if m[3] == b"gcode":
            first_gcode = number
            break
        start = m.end() + int.from_bytes(m[1], "little")
        end = data.find(_PNG_END, start)
        if end > 0 and data.startswith(_PNG_START, start):
            images[number] = bytes(data[start:end + len(_PNG_END)])
    return images.get(max(plate, first_gcode)) or images.get(first_gcode)


def fetch_plate_image(ip: str, access_code: str, task_name: str, gcode_file: str = "") -> Optional[bytes]:
    """Cerca sulla stampante il .3mf con il nome del lavoro e ne legge l'immagine."""
    # Il certificato della stampante è firmato da Bambu Lab, non da un ente pubblico
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    ftp = _ImplicitFTPS(context=context)
    try:
        ftp.connect(ip)
        ftp.login(_USER, access_code)
        ftp.prot_p()
        ftp.voidcmd("TYPE I")

        paths = []
        for folder in _FOLDERS:
            try:
                names = ftp.list_files(folder)
            except ftplib.error_perm:   # cartella che su questo modello non c'è
                continue
            paths += [folder + n for n in names
                      if n.lower().endswith(".3mf") and _stem(n) == _stem(task_name)]
        if not paths:
            return None
        # Più file con lo stesso nome: il più recente ("213 AAAAMMGGhhmmss")
        path = paths[0] if len(paths) == 1 else max(paths, key=lambda p: ftp.sendcmd("MDTM " + p))

        data = bytearray()
        with ftp.transfercmd("RETR " + path) as conn:
            while len(data) < _MAX_BYTES and (chunk := conn.recv(65536)):
                data += chunk
                # Al primo gcode le immagini sono già passate tutte: basta così
                if re.search(rb"Metadata/plate_\d+\.gcode", data[-len(chunk) - 100:]):
                    break
        plate = re.search(r"plate_(\d+)\.gcode", gcode_file)
        return plate_image(bytes(data), int(plate[1]) if plate else 0)
    finally:
        ftp.close()   # senza QUIT: il trasferimento è stato interrotto apposta
