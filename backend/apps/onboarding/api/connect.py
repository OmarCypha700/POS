# ruff: noqa: E501 -- the page's HTML and CSS read better unwrapped.
"""The local server's "Connect a till" page (step 4B.2): how a till comes to trust the
shop's HTTPS. Plain HTML from the server, because a till sees it before it trusts the
certificate (served on plain HTTP by the HTTPS front, which sends everything else to HTTPS).
Local servers only; elsewhere it does not exist."""

from html import escape

import segno
from django.conf import settings
from django.http import Http404, HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.views import APIView

from apps.organisations.models import Tenant
from apps.platform_core.policy import PUBLIC

from .. import local_tls


def _local_folder():
    if getattr(settings, "DEPLOYMENT_MODE", "") != "local":
        raise Http404
    folder = getattr(settings, "LOCAL_TLS_DIR", None)
    if folder is None or local_tls.read_info(folder) is None:
        raise Http404
    return folder


STEPS = """
<h2>1. Install the shop's certificate on this device</h2>
<p><a class="button" href="/connect/shop-ca.crt">Download the shop's certificate</a></p>
<p class="small">Fingerprint (SHA-256), to compare if asked:<br><code>{fingerprint}</code></p>
<details open><summary><strong>Windows PC</strong> (Chrome or Edge)</summary><ol>
<li>Open the downloaded file and press <em>Install Certificate</em>.</li>
<li>Choose <em>Current User</em>, then <em>Place all certificates in the following store</em> →
<em>Browse</em> → <em>Trusted Root Certification Authorities</em>. Finish, and say <em>Yes</em> to the warning.</li>
<li>Close every Chrome or Edge window and open it again.</li></ol></details>
<details><summary><strong>Android phone or tablet</strong></summary><ol>
<li>Open <em>Settings</em> and search for <em>CA certificate</em> (often under <em>Security → Encryption
&amp; credentials → Install a certificate → CA certificate</em>).</li>
<li>Press <em>Install anyway</em> and choose the downloaded file.</li></ol></details>
<details><summary><strong>iPhone or iPad</strong></summary><ol>
<li>Open this page in Safari and download the certificate; allow the profile download.</li>
<li><em>Settings → Profile Downloaded → Install</em>.</li>
<li><em>Settings → General → About → Certificate Trust Settings</em>: turn on the shop's certificate.</li></ol></details>
<h2>2. Open the app</h2>
<p>{links}</p>
<p class="small">Then add it to the home screen or install it, sign in, and choose this till's register.
From then on the till keeps selling when this server or the network is down.</p>
"""

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect a till · {shop}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem;line-height:1.5;color:#111}}
h1{{font-size:1.5rem}} h2{{font-size:1.1rem;margin-top:1.5rem}} .small{{font-size:.9rem;color:#555}}
code{{word-break:break-all;font-size:.8rem}} details{{margin:.5rem 0}} .qr svg{{width:10rem;height:auto}}
.button{{display:inline-block;padding:.5rem 1rem;border-radius:.4rem;background:#111;color:#fff;text-decoration:none}}
.ok{{padding:.75rem;border-radius:.4rem;background:#e8f5e9}}
</style></head><body>
<h1>Connect a till to {shop}</h1>
{status}
<div class="qr">{qr}<p class="small">Scan with a phone to open this page on it: {setup_url}</p></div>
{steps}
</body></html>"""


class ConnectView(APIView):
    authentication_classes = []
    required_permissions = {"GET": PUBLIC}

    @extend_schema(exclude=True)
    def get(self, request):
        folder = _local_folder()
        info = local_tls.read_info(folder)
        tenant = Tenant.objects.order_by("created_at").first()
        shop = escape(tenant.name if tenant else "this shop")
        addresses = [*info["names"], *info["ips"]]
        host = request.get_host().split(":")[0]
        here = host if host in addresses else addresses[0]
        setup_url = f"http://{here}/connect/"
        links = " ".join(
            f'<a class="button" href="https://{escape(a)}/">https://{escape(a)}</a>'
            for a in addresses
        )
        status = (
            '<p class="ok">This device is connected securely. Open the app: '
            f'<a href="https://{escape(here)}/">https://{escape(here)}</a></p>'
            if request.is_secure()
            else ""
        )
        qr = segno.make(setup_url, error="m").svg_inline(scale=4, border=2)
        body = PAGE.format(
            shop=shop,
            status=status,
            qr=qr,
            setup_url=escape(setup_url),
            steps=STEPS.format(fingerprint=escape(info["authority_fingerprint"]), links=links),
        )
        response = HttpResponse(body, content_type="text/html; charset=utf-8")
        response["Cache-Control"] = "no-store"
        return response


class ShopCertificateView(APIView):
    authentication_classes = []
    required_permissions = {"GET": PUBLIC}

    @extend_schema(exclude=True)
    def get(self, request):
        pem = local_tls.authority_pem(_local_folder())
        if pem is None:
            raise Http404
        response = HttpResponse(pem, content_type="application/x-x509-ca-cert")
        response["Content-Disposition"] = 'attachment; filename="shop-till-certificate.crt"'
        response["Cache-Control"] = "no-store"
        return response
