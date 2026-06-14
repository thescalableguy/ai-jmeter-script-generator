import json
import xml.etree.ElementTree as ET
from xml.dom import minidom
from typing import List, Dict, Any, Optional
from .har_parser import HTTPTransaction, HTTPRequest, HTTPHeader, HTTPCookie

def indent_xml(elem, level=0):
    """Recursively indent the XML for clean formatting."""
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        if not elem.tail or not elem.tail.strip():
            elem.tail = i
        for child in elem:
            indent_xml(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = i
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i

def add_string_prop(parent: ET.Element, name: str, value: str):
    """Add a stringProp element."""
    prop = ET.SubElement(parent, "stringProp", {"name": name})
    prop.text = value
    return prop

def add_bool_prop(parent: ET.Element, name: str, value: bool):
    """Add a boolProp element."""
    prop = ET.SubElement(parent, "boolProp", {"name": name})
    prop.text = "true" if value else "false"
    return prop

def add_element_prop(parent: ET.Element, name: str, element_type: str, test_class: str, test_name: str):
    """Add an elementProp structure."""
    prop = ET.SubElement(parent, "elementProp", {
        "name": name,
        "elementType": element_type,
        "guiclass": "ArgumentsPanel" if test_class == "Arguments" else "HTTPArgumentsPanel",
        "testclass": test_class,
        "testname": test_name,
        "enabled": "true"
    })
    return prop

def apply_substitutions(
    transactions: List[HTTPTransaction],
    correlations: List[Dict[str, Any]],
    parameters: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Apply correlations and parameterizations to request URLs, bodies, query params, and headers.
    Returns a list of structured dicts representing the requests to render.
    """
    rendered_requests = []
    
    for tx in transactions:
        req = tx.request
        
        # Clone the properties so we don't modify the transaction objects in place.
        url = req.url
        path = req.path
        host = req.host
        port = req.port
        protocol = req.protocol
        method = req.method
        
        query_params = [dict(p) for p in req.query_params]
        headers = [dict(h) for h in req.headers]
        body = req.body
        
        # Inject dynamic user variables (CSV dataset parameters).
        for p in parameters:
            if p["request_id"] == tx.id:
                val = p["value"]
                var_ref = f"${{{p['var_name']}}}"
                
                if p["location"] == "query":
                    for q in query_params:
                        if q["name"] == p["key"] and q["value"] == val:
                            q["value"] = var_ref
                elif p["location"] == "body" and body:
                    body = body.replace(val, var_ref)
                    
        # Replace hardcoded values with correlation variables.
        for c in correlations:
            if c["target_request_id"] == tx.id:
                val = c["value"]
                var_ref = f"${{{c['suggested_var_name']}}}"
                
                if c["target_location"] == "query":
                    for q in query_params:
                        if q["name"] == c["target_key"] and q["value"] == val:
                            q["value"] = var_ref
                elif c["target_location"] == "body" and body:
                    body = body.replace(val, var_ref)
                elif c["target_location"] == "path":
                    path = path.replace(val, var_ref)
                    url = url.replace(val, var_ref)
                elif c["target_location"] == "header":
                    for h in headers:
                        if h["name"].lower() == c["target_key"].lower():
                            h["value"] = h["value"].replace(val, var_ref)
                            
        # Clean request-specific headers that JMeter handles globally.
        clean_headers = []
        for h in headers:
            h_name = h["name"].lower()
            if not h_name.startswith(':') and h_name not in ('host', 'content-length', 'cookie', 'connection', 'accept-encoding'):
                clean_headers.append(h)
                
        # Link extractors to their source requests.
        extractors = []
        for c in correlations:
            if c["source_request_id"] == tx.id:
                extractors.append(c)
                
        rendered_requests.append({
            "id": tx.id,
            "method": method,
            "url": url,
            "path": path,
            "host": host,
            "port": port,
            "protocol": protocol,
            "query_params": query_params,
            "body": body,
            "mime_type": req.mime_type,
            "headers": clean_headers,
            "extractors": extractors
        })
        
    return rendered_requests

def build_jmx_xml(
    transactions: List[HTTPTransaction],
    grouped_tx: List[Dict[str, Any]],
    correlations: List[Dict[str, Any]],
    parameters: List[Dict[str, Any]]
) -> str:
    """Generate JMeter JMX XML file contents."""
    
    # Prepare requests by running correlation/parameter replacements.
    rendered_requests = apply_substitutions(transactions, correlations, parameters)
    req_map = {r["id"]: r for r in rendered_requests}
    
    # Initialize the JMX document structure.
    root = ET.Element("jmeterTestPlan", {
        "version": "1.2",
        "properties": "5.0",
        "jmeter": "5.5"
    })
    
    root_hash = ET.SubElement(root, "hashTree")
    
    test_plan = ET.SubElement(root_hash, "TestPlan", {
        "guiclass": "TestPlanGui",
        "testclass": "TestPlan",
        "testname": "Automated JMeter Test Plan",
        "enabled": "true"
    })
    add_string_prop(test_plan, "TestPlan.comments", "Generated by Antigravity JMeter Automator")
    add_bool_prop(test_plan, "TestPlan.functional_mode", False)
    add_bool_prop(test_plan, "TestPlan.tearDown_on_shutdown", True)
    add_bool_prop(test_plan, "TestPlan.serialize_threadgroups", False)
    
    # Test-wide user-defined variables.
    udv = add_element_prop(test_plan, "TestPlan.user_defined_variables", "Arguments", "Arguments", "User Defined Variables")
    ET.SubElement(udv, "collectionProp", {"name": "Arguments.arguments"})
    add_string_prop(test_plan, "TestPlan.user_define_classpath", "")
    
    plan_hash = ET.SubElement(root_hash, "hashTree")
    
    thread_group = ET.SubElement(plan_hash, "ThreadGroup", {
        "guiclass": "ThreadGroupGui",
        "testclass": "ThreadGroup",
        "testname": "Users Thread Group",
        "enabled": "true"
    })
    add_string_prop(thread_group, "ThreadGroup.on_sample_error", "continue")
    
    loop_ctrl = ET.SubElement(thread_group, "elementProp", {
        "name": "ThreadGroup.main_controller",
        "elementType": "LoopController",
        "guiclass": "LoopControlPanel",
        "testclass": "LoopController",
        "testname": "Loop Controller",
        "enabled": "true"
    })
    add_bool_prop(loop_ctrl, "LoopController.continue_forever", False)
    add_string_prop(loop_ctrl, "LoopController.loops", "1")
    
    add_string_prop(thread_group, "ThreadGroup.num_threads", "1")
    add_string_prop(thread_group, "ThreadGroup.ramp_time", "1")
    add_bool_prop(thread_group, "ThreadGroup.scheduler", False)
    add_string_prop(thread_group, "ThreadGroup.duration", "")
    add_string_prop(thread_group, "ThreadGroup.delay", "")
    add_bool_prop(thread_group, "ThreadGroup.same_user_on_next_iteration", True)
    
    tg_hash = ET.SubElement(plan_hash, "hashTree")
    
    # Cookie Manager automatically handles standard session cookies.
    cookie_mgr = ET.SubElement(tg_hash, "CookieManager", {
        "guiclass": "CookiePanel",
        "testclass": "CookieManager",
        "testname": "HTTP Cookie Manager",
        "enabled": "true"
    })
    ET.SubElement(cookie_mgr, "collectionProp", {"name": "CookieManager.cookies"})
    add_bool_prop(cookie_mgr, "CookieManager.clearEachIteration", True)
    add_bool_prop(cookie_mgr, "CookieManager.controlledByThreadGroup", False)
    ET.SubElement(tg_hash, "hashTree")
    
    # Set up standard headers for all outgoing requests.
    global_header = ET.SubElement(tg_hash, "HeaderManager", {
        "guiclass": "HeaderPanel",
        "testclass": "HeaderManager",
        "testname": "Global HTTP Header Manager",
        "enabled": "true"
    })
    global_headers_coll = ET.SubElement(global_header, "collectionProp", {"name": "HeaderManager.headers"})
    
    ua_el = ET.SubElement(global_headers_coll, "elementProp", {"name": "", "elementType": "Header"})
    add_string_prop(ua_el, "Header.name", "User-Agent")
    add_string_prop(ua_el, "Header.value", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36")
    
    accept_el = ET.SubElement(global_headers_coll, "elementProp", {"name": "", "elementType": "Header"})
    add_string_prop(accept_el, "Header.name", "Accept")
    add_string_prop(accept_el, "Header.value", "*/*")
    
    ET.SubElement(tg_hash, "hashTree")
    
    # Attach CSV configuration if there are variables to parameterize.
    if parameters:
        csv_config = ET.SubElement(tg_hash, "CSVDataSet", {
            "guiclass": "TestBeanGUI",
            "testclass": "CSVDataSet",
            "testname": "Users CSV Data Set Config",
            "enabled": "true"
        })
        add_string_prop(csv_config, "filename", "users.csv")
        add_string_prop(csv_config, "fileEncoding", "UTF-8")
        
        unique_vars = sorted(list({p["var_name"] for p in parameters}))
        add_string_prop(csv_config, "variableNames", ",".join(unique_vars))
        
        add_bool_prop(csv_config, "ignoreFirstLine", False)
        add_string_prop(csv_config, "delimiter", ",")
        add_bool_prop(csv_config, "quotedData", False)
        add_bool_prop(csv_config, "recycle", True)
        add_bool_prop(csv_config, "stopThread", False)
        add_string_prop(csv_config, "shareMode", "shareMode.all")
        ET.SubElement(tg_hash, "hashTree")
        
    # Build the actual test plan hierarchy using transaction controllers.
    for group in grouped_tx:
        group_name = group["name"]
        req_ids = group["request_ids"]
        
        # Transaction Controller groups related HTTP requests.
        tx_controller = ET.SubElement(tg_hash, "TransactionController", {
            "guiclass": "TransactionControllerGui",
            "testclass": "TransactionController",
            "testname": group_name,
            "enabled": "true"
        })
        add_bool_prop(tx_controller, "TransactionController.parent", True)
        add_bool_prop(tx_controller, "TransactionController.includeTimers", False)
        
        # Transaction Controller HashTree
        tx_hash = ET.SubElement(tg_hash, "hashTree")
        
        for r_id in req_ids:
            if r_id not in req_map:
                continue
            r = req_map[r_id]
            
            # Create HTTPSamplerProxy
            sampler_name = f"{r_id} - {r['method']} {r['path'][:50]}"
            sampler = ET.SubElement(tx_hash, "HTTPSamplerProxy", {
                "guiclass": "HttpTestSampleGui",
                "testclass": "HTTPSamplerProxy",
                "testname": sampler_name,
                "enabled": "true"
            })
            
            args_prop = ET.SubElement(sampler, "elementProp", {
                "name": "HTTPsampler.Arguments",
                "elementType": "Arguments",
                "guiclass": "HTTPArgumentsPanel",
                "testclass": "Arguments",
                "testname": "User Defined Variables",
                "enabled": "true"
            })
            args_coll = ET.SubElement(args_prop, "collectionProp", {"name": "Arguments.arguments"})
            
            # Figure out if the body contains JSON or standard form parameters.
            has_body = r["body"] is not None
            is_json_body = False
            if has_body:
                body_str = r["body"].strip()
                if body_str.startswith("{") or body_str.startswith("[") or any(h["name"].lower() == "content-type" and "json" in h["value"].lower() for h in r["headers"]):
                    is_json_body = True
            
            if has_body and is_json_body:
                add_bool_prop(sampler, "HTTPSampler.postBodyRaw", True)
                body_arg = ET.SubElement(args_coll, "elementProp", {"name": "", "elementType": "HTTPArgument"})
                add_bool_prop(body_arg, "HTTPArgument.always_encode", False)
                add_string_prop(body_arg, "Argument.value", r["body"])
                add_string_prop(body_arg, "Argument.metadata", "=")
            elif has_body:
                # Normal form parameters or plain text payload.
                add_bool_prop(sampler, "HTTPSampler.postBodyRaw", False)
                if "=" in r["body"]:
                    from urllib.parse import parse_qsl
                    for k, v in parse_qsl(r["body"]):
                        arg_el = ET.SubElement(args_coll, "elementProp", {"name": k, "elementType": "HTTPArgument"})
                        add_bool_prop(arg_el, "HTTPArgument.always_encode", True)
                        add_string_prop(arg_el, "Argument.name", k)
                        add_string_prop(arg_el, "Argument.value", v)
                        add_string_prop(arg_el, "Argument.metadata", "=")
                else:
                    add_bool_prop(sampler, "HTTPSampler.postBodyRaw", True)
                    body_arg = ET.SubElement(args_coll, "elementProp", {"name": "", "elementType": "HTTPArgument"})
                    add_bool_prop(body_arg, "HTTPArgument.always_encode", False)
                    add_string_prop(body_arg, "Argument.value", r["body"])
                    add_string_prop(body_arg, "Argument.metadata", "=")
            else:
                # Map URL query parameters directly.
                add_bool_prop(sampler, "HTTPSampler.postBodyRaw", False)
                for q in r["query_params"]:
                    arg_el = ET.SubElement(args_coll, "elementProp", {"name": q["name"], "elementType": "HTTPArgument"})
                    add_bool_prop(arg_el, "HTTPArgument.always_encode", True)
                    add_string_prop(arg_el, "Argument.name", q["name"])
                    add_string_prop(arg_el, "Argument.value", q["value"])
                    add_string_prop(arg_el, "Argument.metadata", "=")
            
            # Map basic HTTP configuration properties.
            add_string_prop(sampler, "HTTPSampler.domain", r["host"])
            add_string_prop(sampler, "HTTPSampler.port", str(r["port"]) if r["port"] not in (80, 443) else "")
            add_string_prop(sampler, "HTTPSampler.protocol", r["protocol"])
            add_string_prop(sampler, "HTTPSampler.contentEncoding", "UTF-8")
            add_string_prop(sampler, "HTTPSampler.path", r["path"])
            add_string_prop(sampler, "HTTPSampler.method", r["method"])
            add_bool_prop(sampler, "HTTPSampler.follow_redirects", True)
            add_bool_prop(sampler, "HTTPSampler.auto_redirects", False)
            add_bool_prop(sampler, "HTTPSampler.use_keepalive", True)
            add_bool_prop(sampler, "HTTPSampler.DO_MULTIPART_POST", False)
            add_string_prop(sampler, "HTTPSampler.embedded_url_re", "")
            add_string_prop(sampler, "HTTPSampler.connect_timeout", "")
            add_string_prop(sampler, "HTTPSampler.response_timeout", "")
            
            sampler_hash = ET.SubElement(tx_hash, "hashTree")
            
            # Add custom request headers inside a Header Manager.
            if r["headers"]:
                s_header = ET.SubElement(sampler_hash, "HeaderManager", {
                    "guiclass": "HeaderPanel",
                    "testclass": "HeaderManager",
                    "testname": f"HTTP Header Manager ({sampler_name})",
                    "enabled": "true"
                })
                s_headers_coll = ET.SubElement(s_header, "collectionProp", {"name": "HeaderManager.headers"})
                for h in r["headers"]:
                    h_el = ET.SubElement(s_headers_coll, "elementProp", {"name": "", "elementType": "Header"})
                    add_string_prop(h_el, "Header.name", h["name"])
                    add_string_prop(h_el, "Header.value", h["value"])
                ET.SubElement(sampler_hash, "hashTree")
                
            # Add extractors to extract session/correlation variables.
            added_vars = set()
            for ex in r["extractors"]:
                var_name = ex["suggested_var_name"]
                if var_name in added_vars:
                    continue
                added_vars.add(var_name)
                
                if ex["source_type"] == "json":
                    json_post = ET.SubElement(sampler_hash, "JSONPostProcessor", {
                        "guiclass": "JSONPostProcessorGui",
                        "testclass": "JSONPostProcessor",
                        "testname": f"JSON Extractor: {var_name}",
                        "enabled": "true"
                    })
                    add_string_prop(json_post, "JSONPostProcessor.referenceNames", var_name)
                    add_string_prop(json_post, "JSONPostProcessor.jsonPathExprs", ex["source_selector"])
                    add_string_prop(json_post, "JSONPostProcessor.match_numbers", "1")
                    add_string_prop(json_post, "JSONPostProcessor.defaultValues", f"ERR_EXTRACT_{var_name}")
                    ET.SubElement(sampler_hash, "hashTree")
                    
                elif ex["source_type"] in ("regex", "header"):
                    reg_ext = ET.SubElement(sampler_hash, "RegexExtractor", {
                        "guiclass": "RegexExtractorGui",
                        "testclass": "RegexExtractor",
                        "testname": f"RegEx Extractor: {var_name}",
                        "enabled": "true"
                    })
                    add_string_prop(reg_ext, "RegexExtractor.useHeaders", "true" if ex["source_location"] == "header" else "false")
                    add_string_prop(reg_ext, "RegexExtractor.refname", var_name)
                    
                    # Create regex pattern depending on source (Set-Cookie vs standard headers)
                    selector = ex["source_selector"]
                    if selector.startswith("Set-Cookie:"):
                        cookie_name = selector.split(":")[-1]
                        regex_pattern = f"{cookie_name}=([^;]+)"
                    elif ex["source_location"] == "header":
                        regex_pattern = f"{selector}:\\s*(.*)"
                    elif selector.startswith("regex:"):
                        regex_pattern = selector.replace("regex:", "")
                    else:
                        regex_pattern = f"({ex['value']})"
                        
                    add_string_prop(reg_ext, "RegexExtractor.regex", regex_pattern)
                    add_string_prop(reg_ext, "RegexExtractor.template", "$1$")
                    add_string_prop(reg_ext, "RegexExtractor.default", f"ERR_EXTRACT_{var_name}")
                    add_string_prop(reg_ext, "RegexExtractor.match_number", "1")
                    ET.SubElement(sampler_hash, "hashTree")
 
    # Attach listeners for test results visualization.
    def _add_result_collector(parent_elem: ET.Element, gui_class: str, test_name: str) -> None:
        """
        Add a ResultCollector (listener) with a correctly formatted SampleSaveConfiguration.
        JMeter 5.5+ serialises SampleSaveConfiguration as a self-closing element with
        plain XML attributes — NOT as nested <boolProp> children.
        """
        rc = ET.SubElement(parent_elem, "ResultCollector", {
            "guiclass": gui_class,
            "testclass": "ResultCollector",
            "testname": test_name,
            "enabled": "true"
        })
        add_bool_prop(rc, "ResultCollector.error_logging", False)
 
        obj_prop = ET.SubElement(rc, "objProp")
        ET.SubElement(obj_prop, "name").text = "saveConfig"
        # Correct format: attributes on the <value> element itself, not children
        ET.SubElement(obj_prop, "value", {
            "class": "SampleSaveConfiguration",
            "time": "true",
            "latency": "true",
            "timestamp": "true",
            "success": "true",
            "label": "true",
            "code": "true",
            "message": "true",
            "threadName": "true",
            "dataType": "true",
            "encoding": "false",
            "assertions": "true",
            "subresults": "true",
            "responseData": "false",
            "samplerData": "false",
            "xml": "false",
            "fieldNames": "true",
            "responseHeaders": "false",
            "requestHeaders": "false",
            "responseDataOnError": "false",
            "saveAssertionResultsFailureMessage": "true",
            "bytes": "true",
            "sentBytes": "true",
            "url": "true",
            "threadCounts": "true",
            "idleTime": "true",
            "connectTime": "true",
        })
        add_string_prop(rc, "filename", "")
 
    _add_result_collector(tg_hash, "ViewResultsFullVisualizer", "View Results Tree")
    ET.SubElement(tg_hash, "hashTree")
 
    _add_result_collector(tg_hash, "SummaryReport", "Summary Report")
    ET.SubElement(tg_hash, "hashTree")
 
    # Pretty print and serialize to final string.
    indent_xml(root)
    xml_str = ET.tostring(root, encoding="utf-8").decode("utf-8")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{xml_str}'
