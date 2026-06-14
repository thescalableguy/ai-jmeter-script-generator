import argparse
import os
import sys
import uvicorn
from jmeter_generator.graph import build_workflow_graph

def run_cli(args):
    """Execute the JMX generation workflow in console command-line mode."""
    if not os.path.exists(args.recording_file):
        print(f"[Error] Input recording file '{args.recording_file}' not found.")
        sys.exit(1)
        
    initial_state = {
        "file_path": args.recording_file,
        "ollama_model": args.model,
        "ollama_url": args.url,
        "transactions": [],
        "grouped_transactions": [],
        "correlations": [],
        "parameters": [],
        "jmx_content": "",
        "output_jmx_path": args.output,
        "logs": [],
        "progress_percent": 0,
        "current_step": "CLI Initialized"
    }
    
    print("\n" + "=" * 60)
    print("      JMeter Scripting Automation Tool - CLI runner")
    print("=" * 60)
    print(f"[*] Input File:      {args.recording_file}")
    print(f"[*] Output JMX:      {args.output}")
    print(f"[*] Ollama Model:    {args.model}")
    print(f"[*] Ollama Endpoint: {args.url}")
    print("-" * 60)
    
    # Load and build graph
    try:
        graph = build_workflow_graph()
        state = initial_state
        
        for event in graph.stream(state, stream_mode="updates"):
            for node, updates in event.items():
                state.update(updates)
                node_label = node.replace('_', ' ').title()
                print(f"[>] Stage completed: {node_label}")
                
                # Print latest log updates
                if "logs" in updates and updates["logs"]:
                    print(f"    ✔ {updates['logs'][-1]}")
                print()
            
        print("=" * 60)
        print("🎉 SUCCESS: Script creation complete!")
        print(f"Generated JMX Location: {state['output_jmx_path']}")
        print("=" * 60 + "\n")
        
    except Exception as e:
        print(f"\n❌ ERROR: Script generation failed! Reason: {str(e)}")
        sys.exit(1)

def run_web(args):
    """Spin up the FastAPI server to serve the UI and SSE generator."""
    # Ensure static files directory exists before starting
    os.makedirs(os.path.join(os.getcwd(), "static"), exist_ok=True)
    
    print("\n" + "=" * 60)
    print("      JMeter Scripting Automation Tool - Web UI mode")
    print("=" * 60)
    print(f"[*] Web Server Address: http://{args.host}:{args.port}")
    print(f"[*] Launching FastAPI server using Uvicorn...")
    print("=" * 60 + "\n")
    
    uvicorn.run("jmeter_generator.web_server:app", host=args.host, port=args.port, log_level="info")

def main():
    parser = argparse.ArgumentParser(description="Automate JMeter JMX scripting from HAR or Mobile proxy logs using LangGraph and Ollama.")
    
    # Subcommands
    parser.add_argument("recording_file", nargs="?", help="Path to input .har or Charles .json session recording file.")
    parser.add_argument("-o", "--output", default="output.jmx", help="Path to save the generated JMeter .jmx file. Defaults to output.jmx")
    parser.add_argument("-m", "--model", default="llama3:latest", help="Ollama LLM model to query. Defaults to llama3:latest")
    parser.add_argument("-u", "--url", default="http://localhost:11434", help="Ollama API base URL. Defaults to http://localhost:11434")
    
    # Web runner settings
    parser.add_argument("--web", action="store_true", help="Start the FastAPI web server interface instead of CLI.")
    parser.add_argument("--host", default="127.0.0.1", help="FastAPI host address when running in web mode.")
    parser.add_argument("--port", type=int, default=8000, help="FastAPI port when running in web mode.")
    
    args = parser.parse_args()
    
    if args.web:
        run_web(args)
    else:
        if not args.recording_file:
            parser.print_help()
            print("\n[!] Error: Please specify a recording file OR add the --web flag to run the web interface.")
            sys.exit(1)
        run_cli(args)

if __name__ == "__main__":
    main()
