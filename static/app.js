document.addEventListener("DOMContentLoaded", () => {
    // UI Elements
    const dropZone = document.getElementById("drop-zone");
    const fileInput = document.getElementById("file-input");
    const filenameLabel = document.getElementById("filename-label");
    const selectedFileInfo = document.getElementById("selected-file-info");
    const clearFileBtn = document.getElementById("clear-file-btn");
    const startBtn = document.getElementById("start-btn");
    
    const ollamaUrlInput = document.getElementById("ollama-url");
    const ollamaModelSelect = document.getElementById("ollama-model");
    const customModelGroup = document.getElementById("custom-model-group");
    const customModelNameInput = document.getElementById("custom-model-name");
    
    const progressPanel = document.getElementById("progress-panel");
    const progressFill = document.getElementById("progress-fill");
    const progressText = document.getElementById("progress-text");
    const progressIcon = document.getElementById("progress-icon");
    
    const stepParse = document.getElementById("step-parse");
    const stepGroup = document.getElementById("step-group");
    const stepCorrelate = document.getElementById("step-correlate");
    const stepParameter = document.getElementById("step-parameter");
    const stepGenerate = document.getElementById("step-generate");
    
    const terminalPanel = document.getElementById("terminal-panel");
    const logTerminal = document.getElementById("log-terminal");
    
    const resultsPanel = document.getElementById("results-panel");
    const statTransactions = document.getElementById("stat-transactions");
    const statCorrelations = document.getElementById("stat-correlations");
    const statParameters = document.getElementById("stat-parameters");
    const downloadBtn = document.getElementById("download-btn");

    let selectedFile = null;
    let activeJobId = null;

    // Toggle custom model input fields
    ollamaModelSelect.addEventListener("change", () => {
        if (ollamaModelSelect.value === "custom") {
            customModelGroup.classList.remove("hidden");
        } else {
            customModelGroup.classList.add("hidden");
        }
    });

    // File Drag & Drop Handlers
    dropZone.addEventListener("click", () => fileInput.click());
    
    dropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
    });
    
    dropZone.addEventListener("dragleave", () => {
        dropZone.classList.remove("dragover");
    });
    
    dropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
        if (e.dataTransfer.files.length > 0) {
            handleFileSelection(e.dataTransfer.files[0]);
        }
    });

    fileInput.addEventListener("change", () => {
        if (fileInput.files.length > 0) {
            handleFileSelection(fileInput.files[0]);
        }
    });

    // Clear chosen file
    clearFileBtn.addEventListener("click", (e) => {
        e.stopPropagation(); // Stop opening file browser dialog
        resetFileSelection();
    });

    function handleFileSelection(file) {
        const ext = file.name.split('.').pop().toLowerCase();
        if (!['har', 'json', 'chlsj'].includes(ext)) {
            appendTerminalLine(`[Error] Unsupported file format: ${file.name}. Please upload a .har, .json, or .chlsj file.`, "text-red");
            alert("Only .har, .json or .chlsj files are supported.");
            return;
        }
        
        selectedFile = file;
        filenameLabel.textContent = file.name;
        selectedFileInfo.classList.remove("hidden");
        
        // Update drag & drop visual content
        dropZone.querySelector("h3").textContent = "File Selected";
        dropZone.querySelector(".upload-desc").innerHTML = `Ready to parse: <strong>${file.name}</strong>`;
        dropZone.querySelector(".file-limits").textContent = `Size: ${(file.size / 1024 / 1024).toFixed(2)} MB`;
        
        // Enable start button
        startBtn.classList.remove("disabled");
        startBtn.removeAttribute("disabled");
    }

    function resetFileSelection() {
        selectedFile = null;
        fileInput.value = "";
        selectedFileInfo.classList.add("hidden");
        
        // Restore drag & drop visual defaults
        dropZone.querySelector("h3").textContent = "Upload Recording File";
        dropZone.querySelector(".upload-desc").innerHTML = "Drag & drop your <strong>.har</strong> or Charles Proxy <strong>.chlsj / .json</strong> file here";
        dropZone.querySelector(".file-limits").textContent = "Or click to browse from local filesystem";
        
        // Disable start button
        startBtn.classList.add("disabled");
        startBtn.setAttribute("disabled", "true");
    }

    // Append output line to scrollable console terminal
    function appendTerminalLine(text, className = "") {
        const line = document.createElement("div");
        line.className = `terminal-line ${className}`;
        line.textContent = `$ ${text}`;
        logTerminal.appendChild(line);
        logTerminal.scrollTop = logTerminal.scrollHeight;
    }

    function clearTerminal() {
        logTerminal.innerHTML = "";
    }

    // Progress stepper visual state updates
    function setStepState(stepElement, state) {
        // state can be: 'inactive', 'active', 'completed'
        stepElement.classList.remove("active", "completed");
        if (state === "active") {
            stepElement.classList.add("active");
            // Set icon to loading or active style
            stepElement.querySelector(".step-badge i").className = "fa-solid fa-spinner fa-spin";
        } else if (state === "completed") {
            stepElement.classList.add("completed");
            stepElement.querySelector(".step-badge i").className = "fa-solid fa-circle-check";
        } else {
            // Restore default icon
            if (stepElement === stepParse) stepElement.querySelector(".step-badge i").className = "fa-solid fa-hourglass-start";
            if (stepElement === stepGroup) stepElement.querySelector(".step-badge i").className = "fa-solid fa-folder-tree";
            if (stepElement === stepCorrelate) stepElement.querySelector(".step-badge i").className = "fa-solid fa-link";
            if (stepElement === stepParameter) stepElement.querySelector(".step-badge i").className = "fa-solid fa-user-gear";
            if (stepElement === stepGenerate) stepElement.querySelector(".step-badge i").className = "fa-solid fa-file-export";
        }
    }

    // Generate Action
    startBtn.addEventListener("click", async () => {
        if (!selectedFile) return;

        // Reset UI states
        clearTerminal();
        resultsPanel.classList.add("hidden");
        progressPanel.classList.remove("hidden");
        terminalPanel.classList.remove("hidden");
        
        progressFill.style.width = "0%";
        progressText.textContent = "0% Completed";
        progressIcon.className = "fa-solid fa-arrows-spin fa-spin header-icon text-cyan";
        
        setStepState(stepParse, "inactive");
        setStepState(stepGroup, "inactive");
        setStepState(stepCorrelate, "inactive");
        setStepState(stepParameter, "inactive");
        setStepState(stepGenerate, "inactive");

        // Lock configuration controls during work
        startBtn.setAttribute("disabled", "true");
        startBtn.classList.add("disabled");
        clearFileBtn.setAttribute("disabled", "true");
        ollamaUrlInput.setAttribute("disabled", "true");
        ollamaModelSelect.setAttribute("disabled", "true");
        customModelNameInput.setAttribute("disabled", "true");
        dropZone.style.pointerEvents = "none";

        appendTerminalLine("Initializing connection to generator backend...");

        // Prepare multi-part request body
        const formData = new FormData();
        formData.append("file", selectedFile);
        
        let targetModel = ollamaModelSelect.value;
        if (targetModel === "custom") {
            targetModel = customModelNameInput.value.trim() || "llama3:latest";
        }
        formData.append("model", targetModel);
        formData.append("ollama_url", ollamaUrlInput.value.trim());

        try {
            const response = await fetch("/api/generate", {
                method: "POST",
                body: formData
            });

            if (!response.ok) {
                const errJson = await response.json().catch(() => ({detail: "Server returned error"}));
                throw new Error(errJson.detail || "Server error initiating stream.");
            }

            // Stream decoding loop
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";

            while (true) {
                const { value, done } = await reader.read();
                if (done) break;

                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n");
                
                // Keep the final partial line back in buffer
                buffer = lines.pop();

                for (const line of lines) {
                    const cleanLine = line.trim();
                    if (cleanLine.startsWith("data: ")) {
                        const eventData = JSON.parse(cleanLine.substring(6));
                        processWorkflowEvent(eventData);
                    }
                }
            }

        } catch (error) {
            console.error(error);
            appendTerminalLine(`Execution halted: ${error.message}`, "text-red");
            progressIcon.className = "fa-solid fa-circle-xmark header-icon text-red";
            
            // Re-enable form fields
            unlockFormControls();
        }
    });

    function processWorkflowEvent(data) {
        if (data.status === "failed") {
            appendTerminalLine(`Error during workflow execution: ${data.log}`, "text-red");
            progressIcon.className = "fa-solid fa-circle-xmark header-icon text-red";
            unlockFormControls();
            return;
        }

        // Print node log
        if (data.log) {
            appendTerminalLine(data.log);
        }

        // Set progress indicator
        if (data.percent !== undefined) {
            progressFill.style.width = `${data.percent}%`;
            progressText.textContent = `${data.percent}% Completed`;
        }

        // Stepper state transitions
        if (data.step) {
            if (data.step.includes("Parsing")) {
                setStepState(stepParse, "active");
            } else if (data.step.includes("Grouping")) {
                setStepState(stepParse, "completed");
                setStepState(stepGroup, "active");
            } else if (data.step.includes("Correlations")) {
                setStepState(stepParse, "completed");
                setStepState(stepGroup, "completed");
                setStepState(stepCorrelate, "active");
            } else if (data.step.includes("Parameters")) {
                setStepState(stepParse, "completed");
                setStepState(stepGroup, "completed");
                setStepState(stepCorrelate, "completed");
                setStepState(stepParameter, "active");
            } else if (data.step.includes("JMX") || data.step.includes("Generation")) {
                setStepState(stepParse, "completed");
                setStepState(stepGroup, "completed");
                setStepState(stepCorrelate, "completed");
                setStepState(stepParameter, "completed");
                setStepState(stepGenerate, "active");
            }
        }

        // Keep counting parsed metrics dynamically
        if (data.transactions_count !== undefined) {
            statTransactions.textContent = data.transactions_count;
        }
        if (data.correlations_count !== undefined) {
            statCorrelations.textContent = data.correlations_count;
        }
        if (data.parameters_count !== undefined) {
            statParameters.textContent = data.parameters_count;
        }

        // Workflow completed successfully
        if (data.status === "completed") {
            activeJobId = data.job_id;
            
            // Set all stepper items as completed
            setStepState(stepParse, "completed");
            setStepState(stepGroup, "completed");
            setStepState(stepCorrelate, "completed");
            setStepState(stepParameter, "completed");
            setStepState(stepGenerate, "completed");
            
            progressIcon.className = "fa-solid fa-circle-check header-icon text-green";
            appendTerminalLine("Generator completed! JMX script packages are ready for deployment.", "text-green");
            
            // Render dashboard panel
            resultsPanel.classList.remove("hidden");
            
            // Scroll to dashboard panel smoothly
            resultsPanel.scrollIntoView({ behavior: 'smooth' });
            
            // Unlock fields
            unlockFormControls();
        }
    }

    function unlockFormControls() {
        startBtn.removeAttribute("disabled");
        startBtn.classList.remove("disabled");
        clearFileBtn.removeAttribute("disabled");
        ollamaUrlInput.removeAttribute("disabled");
        ollamaModelSelect.removeAttribute("disabled");
        customModelNameInput.removeAttribute("disabled");
        dropZone.style.pointerEvents = "auto";
    }

    // Trigger file download
    downloadBtn.addEventListener("click", () => {
        if (!activeJobId) return;
        window.location.href = `/api/download/${activeJobId}`;
    });
});
