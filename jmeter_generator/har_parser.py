import json
import re
from urllib.parse import urlparse, parse_qsl
from typing import List, Dict, Any, Optional
from pydantic import BaseModel

class HTTPHeader(BaseModel):
    name: str
    value: str

class HTTPCookie(BaseModel):
    name: str
    value: str

class HTTPRequest(BaseModel):
    id: int
    method: str
    url: str
    protocol: str
    host: str
    port: int
    path: str
    headers: List[HTTPHeader]
    cookies: List[HTTPCookie]
    query_params: List[Dict[str, str]]
    body: Optional[str] = None
    mime_type: Optional[str] = None

class HTTPResponse(BaseModel):
    status: int
    headers: List[HTTPHeader]
    cookies: List[HTTPCookie]
    body: Optional[str] = None
    mime_type: Optional[str] = None

class HTTPTransaction(BaseModel):
    id: int
    request: HTTPRequest
    response: HTTPResponse

# List of file extensions to filter out (static assets)
STATIC_EXTENSIONS = {
    '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', 
    '.woff', '.woff2', '.ttf', '.otf', '.eot', '.mp4', '.mp3', 
    '.pdf', '.zip', '.gz', '.map', '.webmanifest'
}

# List of domains/subdomains to filter out (telemetry, analytics, ads)
EXCLUDED_DOMAINS = [
    'google-analytics.com', 'analytics.google.com', 'doubleclick.net',
    'sentry.io', 'facebook.net', 'hotjar.com', 'crashlytics.com',
    'mixpanel.com', 'amplitude.com', 'optimizely.com'
]

def should_filter_request(url: str) -> bool:
    """Check if the URL points to a static asset or an analytics site."""
    parsed = urlparse(url)
    path = parsed.path.lower()
    host = parsed.netloc.lower()
    
    # Check extension
    for ext in STATIC_EXTENSIONS:
        if path.endswith(ext):
            return True
            
    # Check excluded domains
    for domain in EXCLUDED_DOMAINS:
        if domain in host:
            return True
            
    return False

def parse_url_details(url: str) -> Dict[str, Any]:
    """Extract protocol, host, port, path, and query parameters from URL."""
    parsed = urlparse(url)
    protocol = parsed.scheme
    host = parsed.hostname or ""
    
    # Get port
    if parsed.port:
        port = parsed.port
    elif protocol == 'https':
        port = 443
    else:
        port = 80
        
    path = parsed.path
    if not path:
        path = "/"
        
    query_params = []
    for k, v in parse_qsl(parsed.query):
        query_params.append({"name": k, "value": v})
        
    return {
        "protocol": protocol,
        "host": host,
        "port": port,
        "path": path,
        "query_params": query_params
    }

def normalize_har(har_data: Dict[str, Any]) -> List[HTTPTransaction]:
    """Parse a standard Browser HAR file."""
    transactions = []
    entries = har_data.get("log", {}).get("entries", [])
    
    seq_id = 1
    for entry in entries:
        req_data = entry.get("request", {})
        resp_data = entry.get("response", {})
        url = req_data.get("url", "")
        
        if not url or should_filter_request(url):
            continue
            
        url_details = parse_url_details(url)
        
        # Parse headers
        req_headers = [HTTPHeader(name=h.get("name", ""), value=h.get("value", "")) for h in req_data.get("headers", [])]
        resp_headers = [HTTPHeader(name=h.get("name", ""), value=h.get("value", "")) for h in resp_data.get("headers", [])]
        
        # Parse cookies
        req_cookies = [HTTPCookie(name=c.get("name", ""), value=c.get("value", "")) for c in req_data.get("cookies", [])]
        resp_cookies = [HTTPCookie(name=c.get("name", ""), value=c.get("value", "")) for c in resp_data.get("cookies", [])]
        
        # Request body
        post_data = req_data.get("postData", {})
        req_body = post_data.get("text")
        req_mime = post_data.get("mimeType")
        
        # Response body
        content_data = resp_data.get("content", {})
        resp_body = content_data.get("text")
        resp_mime = content_data.get("mimeType")
        
        request = HTTPRequest(
            id=seq_id,
            method=req_data.get("method", "GET"),
            url=url,
            protocol=url_details["protocol"],
            host=url_details["host"],
            port=url_details["port"],
            path=url_details["path"],
            headers=req_headers,
            cookies=req_cookies,
            query_params=url_details["query_params"],
            body=req_body,
            mime_type=req_mime
        )
        
        response = HTTPResponse(
            status=resp_data.get("status", 200),
            headers=resp_headers,
            cookies=resp_cookies,
            body=resp_body,
            mime_type=resp_mime
        )
        
        transactions.append(HTTPTransaction(id=seq_id, request=request, response=response))
        seq_id += 1
        
    return transactions

def normalize_charles_json(charles_data: List[Dict[str, Any]]) -> List[HTTPTransaction]:
    """Parse Charles Proxy session JSON format."""
    transactions = []
    
    seq_id = 1
    for item in charles_data:
        # Charles has root level details, or it might be wrapped
        method = item.get("method")
        host = item.get("host")
        path = item.get("path", "")
        
        if not method or not host:
            continue
            
        protocol = item.get("protocol", "https")
        port = item.get("port")
        if not port:
            port = 443 if protocol == "https" else 80
            
        query = item.get("query", "")
        url = f"{protocol}://{host}:{port}{path}"
        if query:
            url += f"?{query}"
            
        if should_filter_request(url):
            continue
            
        url_details = parse_url_details(url)
        
        # Parse Charles request/response structures
        charles_req = item.get("request", {})
        charles_resp = item.get("response", {})
        
        req_headers = [HTTPHeader(name=h.get("name", ""), value=h.get("value", "")) for h in charles_req.get("headers", [])]
        resp_headers = [HTTPHeader(name=h.get("name", ""), value=h.get("value", "")) for h in charles_resp.get("headers", [])]
        
        # In Charles JSON, cookies are usually in request headers (e.g. Cookie: ...)
        # Let's extract them manually or represent as empty, CookieManager handles it anyway
        req_cookies = []
        resp_cookies = []
        for h in req_headers:
            if h.name.lower() == 'cookie':
                # Parse cookie string
                parts = h.value.split(';')
                for part in parts:
                    if '=' in part:
                        k, v = part.strip().split('=', 1)
                        req_cookies.append(HTTPCookie(name=k, value=v))
                        
        # Get request/response bodies
        req_body = None
        req_body_struct = charles_req.get("body", {})
        if isinstance(req_body_struct, dict):
            req_body = req_body_struct.get("text")
        elif isinstance(req_body_struct, str):
            req_body = req_body_struct
            
        req_mime = charles_req.get("mimeType")
        
        resp_body = None
        resp_body_struct = charles_resp.get("body", {})
        if isinstance(resp_body_struct, dict):
            resp_body = resp_body_struct.get("text")
        elif isinstance(resp_body_struct, str):
            resp_body = resp_body_struct
            
        resp_mime = charles_resp.get("mimeType")
        
        request = HTTPRequest(
            id=seq_id,
            method=method,
            url=url,
            protocol=protocol,
            host=host,
            port=port,
            path=path,
            headers=req_headers,
            cookies=req_cookies,
            query_params=url_details["query_params"],
            body=req_body,
            mime_type=req_mime
        )
        
        response = HTTPResponse(
            status=item.get("status_code") or charles_resp.get("status", 200),
            headers=resp_headers,
            cookies=resp_cookies,
            body=resp_body,
            mime_type=resp_mime
        )
        
        transactions.append(HTTPTransaction(id=seq_id, request=request, response=response))
        seq_id += 1
        
    return transactions

def parse_recording_file(file_path: str) -> List[HTTPTransaction]:
    """Parse file based on its contents, supporting standard HAR or Charles JSON."""
    with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
        data = json.load(f)
        
    if isinstance(data, dict) and "log" in data:
        return normalize_har(data)
    elif isinstance(data, list):
        return normalize_charles_json(data)
    else:
        raise ValueError("Unsupported recording format. Must be a valid Browser HAR file or Charles Proxy session JSON.")
