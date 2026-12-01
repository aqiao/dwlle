import argparse
import base64
import hashlib
import html
import json
import re
import secrets
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> Request | None:
        return None


def encode_token_segment(segment: str) -> dict[str, object]:
    normalized = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(normalized))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Get an OIDC token through Authorization Code + PKCE"
    )
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--client-id", default="dwlle-web")
    parser.add_argument("--redirect-uri", default="http://127.0.0.1:5173")
    args = parser.parse_args()

    opener = build_opener(
        HTTPCookieProcessor(
            CookieJar(policy=DefaultCookiePolicy(secure_protocols=("https", "wss", "http")))
        ),
        NoRedirectHandler(),
    )
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    parameters = {
        "client_id": args.client_id,
        "redirect_uri": args.redirect_uri,
        "response_type": "code",
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    authorization_url = f"{args.issuer}/protocol/openid-connect/auth?{urlencode(parameters)}"
    with opener.open(authorization_url, timeout=30) as response:
        login_html = response.read().decode()
    match = re.search(r"<form[^>]+action=\"([^\"]+)\"", login_html)
    if match is None:
        raise RuntimeError("Keycloak login form was not found")
    form_action = html.unescape(match.group(1))
    request = Request(
        form_action,
        data=urlencode({"username": args.username, "password": args.password}).encode(),
        method="POST",
    )
    try:
        with opener.open(request, timeout=30) as response:
            location = response.headers.get("Location", "")
    except HTTPError as error:
        if 300 <= error.code < 400:
            location = error.headers.get("Location", "")
        else:
            content = error.read().decode(errors="replace")
            text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", content)))
            detail = text.strip()[-500:]
            raise RuntimeError(f"OIDC login form failed ({error.code}): {detail}") from error
    query = parse_qs(urlparse(location).query)
    if query.get("state") != [state] or "code" not in query:
        raise RuntimeError("OIDC authorization state or code is invalid")
    token_request = Request(
        f"{args.issuer}/protocol/openid-connect/token",
        data=urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": args.client_id,
                "code": query["code"][0],
                "code_verifier": verifier,
                "redirect_uri": args.redirect_uri,
            }
        ).encode(),
        method="POST",
    )
    with opener.open(token_request, timeout=30) as response:
        token_response = json.load(response)
    id_token = token_response["id_token"]
    if encode_token_segment(id_token.split(".")[1])["nonce"] != nonce:
        raise RuntimeError("OIDC nonce does not match")
    access_token = token_response["access_token"]
    subject = encode_token_segment(access_token.split(".")[1])["sub"]
    print(json.dumps({"access_token": access_token, "subject": subject}))


if __name__ == "__main__":
    main()
