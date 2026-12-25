"""Synk mot Google Drive (datorn).

I Drive skapas en synlig mapp "Servicebok" med
  servicebok.json      – alla bilar/poster/ögonblicksbilder (synkformatet i logbook.py)
  bilagor/<uid><ext>   – kvitton, bilder och bilfoton (oföränderliga)

Behörighet: drive.file – appen ser bara filer den själv har skapat.
Mobilappen (ui/webstore.js) använder exakt samma struktur. Båda OAuth-klienterna
(skrivbord + webb) måste ligga i samma Google Cloud-projekt.
"""
from __future__ import annotations

import json
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
ROOT_NAME, ATT_NAME, STATE_NAME = "Servicebok", "bilagor", "servicebok.json"


class DriveSync:
    def __init__(self, data_dir: Path, client_id: str, client_secret: str):
        self.token_path = Path(data_dir) / "google_token.json"
        self.client_id, self.client_secret = (client_id or "").strip(), (client_secret or "").strip()
        self._sess = None
        self._ids: dict = {}

    # ------------------------------------------------------------ inloggning
    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @property
    def connected(self) -> bool:
        return self.token_path.exists()

    def connect(self) -> None:
        from google_auth_oauthlib.flow import InstalledAppFlow
        if not self.configured:
            raise RuntimeError("Google-klient-ID och hemlighet saknas (Inställningar → Google Drive).")
        cfg = {"installed": {"client_id": self.client_id, "client_secret": self.client_secret,
                             "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                             "token_uri": "https://oauth2.googleapis.com/token",
                             "redirect_uris": ["http://localhost"]}}
        flow = InstalledAppFlow.from_client_config(cfg, SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True, prompt="consent",
                                      success_message="Klart! Du kan stänga fliken och gå tillbaka till Servicebok.")
        self.token_path.write_text(creds.to_json(), "utf-8")
        self._sess = None

    def disconnect(self) -> None:
        self.token_path.unlink(missing_ok=True)
        self._sess, self._ids = None, {}

    def _session(self):
        if self._sess is None:
            from google.auth.transport.requests import AuthorizedSession, Request
            from google.oauth2.credentials import Credentials
            if not self.connected:
                raise RuntimeError("Inte inloggad på Google Drive")
            creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
            if not creds.valid and creds.refresh_token:
                from google.auth.exceptions import RefreshError
                try:
                    creds.refresh(Request())
                except RefreshError:
                    self.disconnect()
                    raise RuntimeError(self.EXPIRED)
                self.token_path.write_text(creds.to_json(), "utf-8")
            self._sess = AuthorizedSession(creds)
        return self._sess

    EXPIRED = ("Inloggningen till Google har gått ut (det händer var 7:e dag om appen står i testläge). "
               "Klicka på Logga in på Google igen.")

    def _req(self, method, url, **kw):
        from google.auth.exceptions import RefreshError
        try:
            r = self._session().request(method, url, timeout=60, **kw)
        except RefreshError:
            self.disconnect()
            raise RuntimeError(self.EXPIRED)
        if r.status_code >= 400:
            raise RuntimeError(f"Google Drive svarade {r.status_code}: {r.text[:300]}")
        return r

    # ------------------------------------------------------------ filer
    def _find(self, name: str, parent: str | None, folder: bool = False) -> str | None:
        q = [f"name = '{name}'", "trashed = false"]
        q.append(f"mimeType {'=' if folder else '!='} '{FOLDER}'")
        if parent:
            q.append(f"'{parent}' in parents")
        r = self._req("GET", f"{API}/files", params={"q": " and ".join(q), "fields": "files(id)",
                                                       "spaces": "drive", "orderBy": "createdTime"})
        files = r.json().get("files", [])
        return files[0]["id"] if files else None

    def _mkdir(self, name: str, parent: str | None) -> str:
        meta = {"name": name, "mimeType": FOLDER, **({"parents": [parent]} if parent else {})}
        return self._req("POST", f"{API}/files", json=meta, params={"fields": "id"}).json()["id"]

    def _folders(self) -> tuple[str, str]:
        if not self._ids:
            root = self._find(ROOT_NAME, None, True) or self._mkdir(ROOT_NAME, None)
            att = self._find(ATT_NAME, root, True) or self._mkdir(ATT_NAME, root)
            self._ids = {"root": root, "att": att}
        return self._ids["root"], self._ids["att"]

    def _list(self, folder: str) -> dict[str, str]:
        out, token = {}, None
        while True:
            params = {"q": f"'{folder}' in parents and trashed = false",
                      "fields": "nextPageToken, files(id, name)", "pageSize": 1000}
            if token:
                params["pageToken"] = token
            j = self._req("GET", f"{API}/files", params=params).json()
            out.update({f["name"]: f["id"] for f in j.get("files", [])})
            token = j.get("nextPageToken")
            if not token:
                return out

    def _download(self, file_id: str) -> bytes:
        return self._req("GET", f"{API}/files/{file_id}", params={"alt": "media"}).content

    def _upload(self, name: str, parent: str, data: bytes, mime: str, file_id: str | None = None) -> dict:
        boundary = "servicebok_boundary_7f3a"
        meta = {"name": name} if file_id else {"name": name, "parents": [parent]}
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(meta)}\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n").encode() \
            + data + f"\r\n--{boundary}--".encode()
        headers = {"Content-Type": f"multipart/related; boundary={boundary}"}
        params = {"uploadType": "multipart", "fields": "id, version"}
        if file_id:
            return self._req("PATCH", f"{UPLOAD}/files/{file_id}", data=body, headers=headers, params=params).json()
        return self._req("POST", f"{UPLOAD}/files", data=body, headers=headers, params=params).json()

    def _version(self, file_id: str) -> str:
        return self._req("GET", f"{API}/files/{file_id}", params={"fields": "version"}).json()["version"]

    # ------------------------------------------------------------ synk
    def sync(self, lb) -> dict:
        from logbook import Logbook
        root, att = self._folders()
        stats: dict = {"uploaded_files": 0, "uploaded_state": False}
        for _attempt in range(3):
            fid = self._find(STATE_NAME, root)
            remote, ver = None, None
            if fid:
                ver = self._version(fid)
                remote = json.loads(self._download(fid).decode("utf-8"))
            files = self._list(att)
            by_uid = {n.rsplit(".", 1)[0] if "." in n else n: i for n, i in files.items()}

            def fetch(uid, ext):
                i = files.get(uid + (ext or "")) or by_uid.get(uid)
                return self._download(i) if i else None

            if remote:
                stats.update(lb.merge_state(remote, fetch))
            else:
                stats.update(lb.fetch_missing_files(fetch))
            for uid, ext in lb.file_uids().items():
                if uid in by_uid:
                    continue
                p = lb.file_path_for_uid(uid)
                if p:
                    self._upload(uid + ext, att, p.read_bytes(), "application/octet-stream")
                    stats["uploaded_files"] += 1
            local = lb.export_state()
            if Logbook.state_signature(local) != Logbook.state_signature(remote):
                if fid and self._version(fid) != ver:
                    continue                      # någon annan hann synka – gör om
                data = json.dumps(local, ensure_ascii=False).encode("utf-8")
                self._upload(STATE_NAME, root, data, "application/json", fid)
                stats["uploaded_state"] = True
            return stats
        raise RuntimeError("Synken krockade flera gånger i rad med en annan enhet. Försök igen.")
