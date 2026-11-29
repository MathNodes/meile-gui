import requests
from requests.packages.urllib3.util.retry import Retry
from urllib3.exceptions import InsecureRequestWarning
from requests.adapters import HTTPAdapter

DEFAULT_TIMEOUT = 5  # seconds

class TimeoutHTTPAdapter(HTTPAdapter):
    def __init__(self, *args, **kwargs):
        self.timeout = kwargs.pop("timeout", DEFAULT_TIMEOUT)
        super().__init__(*args, **kwargs)

    def send(self, request, **kwargs):
        kwargs["timeout"] = kwargs.get("timeout", self.timeout)
        return super().send(request, **kwargs)

class TimeoutSession(requests.Session):
    def __init__(self, timeout=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._timeout = timeout or DEFAULT_TIMEOUT

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", self._timeout)
        return super().request(*args, **kwargs)

class MakeRequest():
    # TIMEOUT is the timeout of a single attempt (in seconds), not of the whole
    # call: with the default RETRIES=2 a request that keeps timing out can take
    # up to TIMEOUT * (RETRIES + 1) seconds before it gives up.  Pass RETRIES=0
    # when the caller does its own retrying (for example by walking a list of
    # servers one by one) and wants a hard TIMEOUT per attempt.
    def __init__(self, TIMEOUT=DEFAULT_TIMEOUT, headers=None, RETRIES=2):
        self.headers = headers
        self.timeout = TIMEOUT
        self.retries = RETRIES

    def hadapter(self):
        if 'DEFAULT_METHOD_WHITELIST' in dir(Retry):
            retries = Retry(
                total=self.retries,
                status_forcelist=[429, 500, 502, 503, 504],
                method_whitelist=["HEAD", "GET", "OPTIONS"]
            )
        else:
            retries = Retry(
                total=self.retries,
                status_forcelist=[429, 500, 502, 503, 504],
                allowed_methods=["HEAD", "GET", "OPTIONS"]
            )

        requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)

        http = TimeoutSession(timeout=self.timeout)
        http.headers.update(self.headers or {})
        # Pass the timeout to the adapters as well: the session already sets it
        # on every request, but this keeps the timeout enforced even if a call
        # bypasses the session level.
        http.mount("http://", TimeoutHTTPAdapter(max_retries=retries, timeout=self.timeout))
        http.mount("https://", TimeoutHTTPAdapter(max_retries=retries, timeout=self.timeout))
        return http
