import os
import uuid
import json
import anyio
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from .graph import build_workflow_graph

app = FastAPI(title="JMeter Scripting Automator", description="FastAPI server to automate JMeter JMX generation")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Workspace directories for files
WORKSPACE_DIR = os.getcwd()
UPLOAD_DIR = os.path.join(WORKSPACE_DIR, "uploads")
OUTPUT_DIR = os.path.join(WORKSPACE_DIR, "outputs")

# Create dirs if they don't exist
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Cache to download JMX files
generated_files = {}

async def run_langgraph_workflow_sse(file_path: str, model: str, ollama_url: str, job_id: str):
    """Generator function that runs the LangGraph workflow and streams events as SSE."""
    output_filename = f"jmeter_script_{uuid.uuid4().hex[:8]}.jmx"
    output_path = os.path.join(OUTPUT_DIR, output_filename)
    
    # Initialize state
    state = {
        "file_path": file_path,
        "ollama_model": model,
        "ollama_url": ollama_url,
        "transactions": [],
        "grouped_transactions": [],
        "correlations": [],
        "parameters": [],
        "jmx_content": "",
        "output_jmx_path": output_path,
        "logs": [],
        "progress_percent": 0,
        "current_step": "Starting Workflow"
    }
    
    yield f"data: {json.dumps({'status': 'running', 'step': 'Initialization', 'percent': 5, 'log': 'Starting JMeter generator workspace...'})}\n\n"
    
    graph = build_workflow_graph()
    
    # Execution step mapping for UI labels
    node_labels = {
        "parse_har": "Parsing & Filtering Session Log",
        "group_transactions": "Grouping Requests via Ollama",
        "detect_correlations": "Detecting Dynamic Correlations",
        "parameterize_inputs": "Identifying Input Parameters",
        "generate_jmx": "Generating JMX Test Plan"
    }
    
    try:
        async for event in graph.astream(state, stream_mode="updates"):
            for node, updates in event.items():
                state.update(updates)
                label = node_labels.get(node, node.replace('_', ' ').title())
                
                # Send latest logs
                all_logs = state.get("logs", [])
                latest_log = all_logs[-1] if all_logs else ""
                
                # Send dynamic data updates at critical nodes to populate stats on frontend
                payload = {
                    "status": "running",
                    "step": label,
                    "percent": state["progress_percent"],
                    "log": latest_log,
                    "logs_list": all_logs
                }
                
                # If we completed grouping, add group info
                if node == "group_transactions":
                    payload["transactions_count"] = len(state["grouped_transactions"])
                # If we completed correlation, add rules info
                elif node == "detect_correlations":
                    payload["correlations_count"] = len(state["correlations"])
                # If we completed parameterization, add variables info
                elif node == "parameterize_inputs":
                    payload["parameters_count"] = len(state["parameters"])
                    
                yield f"data: {json.dumps(payload)}\n\n"
            
    except Exception as e:
        err_msg = f"Workflow failed during execution: {str(e)}"
        yield f"data: {json.dumps({'status': 'failed', 'log': err_msg})}\n\n"
        # Cleanup temp file
        if os.path.exists(file_path):
            os.remove(file_path)
        return

    # Cache output path in memory for the download route
    generated_files[job_id] = output_path
    
    # Yield completion payload
    yield f"data: {json.dumps({'status': 'completed', 'percent': 100, 'job_id': job_id, 'log': 'Workflow complete! JMeter script generated successfully.'})}\n\n"
    
    # Cleanup upload temp file
    if os.path.exists(file_path):
        os.remove(file_path)

@app.post("/api/generate")
async def generate_jmx(
    file: UploadFile = File(...),
    model: str = Form("llama3:latest"),
    ollama_url: str = Form("http://localhost:11434")
):
    """
    HTTP POST endpoint that uploads the recording file, creates a job, 
    and returns a Server-Sent Events (SSE) stream of progress updates.
    """
    # Verify file extension
    filename = file.filename or "session.har"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ('.har', '.json', '.chlsj'):
        raise HTTPException(status_code=400, detail="Unsupported file format. Upload .har, .json, or .chlsj files.")
        
    job_id = str(uuid.uuid4())
    temp_path = os.path.join(UPLOAD_DIR, f"{job_id}{ext}")
    
    # Save file contents
    try:
        with open(temp_path, "wb") as buffer:
            contents = await file.read()
            buffer.write(contents)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to upload file: {str(e)}")
        
    # Return Streaming Response
    return StreamingResponse(
        run_langgraph_workflow_sse(temp_path, model, ollama_url, job_id),
        media_type="text/event-stream"
    )

@app.get("/api/download/{job_id}")
async def download_file(job_id: str):
    """Download the generated .jmx file matching the job ID."""
    jmx_path = generated_files.get(job_id)
    if not jmx_path or not os.path.exists(jmx_path):
        raise HTTPException(status_code=404, detail="Requested JMeter script not found or expired.")
        
    return FileResponse(
        path=jmx_path,
        media_type="application/octet-stream",
        filename="automated_script.jmx"
    )

# Serve static folder
static_path = os.path.join(WORKSPACE_DIR, "static")
if os.path.exists(static_path):
    app.mount("/", StaticFiles(directory=static_path, html=True), name="static")
