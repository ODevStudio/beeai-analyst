import os
import asyncio
import hashlib
import tempfile
from typing import Any, AsyncGenerator, Optional
from contextlib import asynccontextmanager
from pathlib import Path
import logging
import uvicorn
import orjson
from config import SYSTEM_INSTRUCTIONS, HTML_TEMPLATE

# --- Logging Configuration (Moved up for visibility) ---
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("BeeAI")
logger.setLevel(logging.INFO)

# --- FastAPI Imports ---
from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

# --- Configuration ---
# Use environment variables with defaults for flexibility
os.environ["OPENAI_API_KEY"] = os.getenv("OPENAI_API_KEY", "ollama")
os.environ["OPENAI_BASE_URL"] = os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1")

# --- RAG Imports (docling + chromadb) - Optional ---
RAG_AVAILABLE = False
try:
    from docling.document_converter import DocumentConverter
    from docling.datamodel.base_models import InputFormat
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    import chromadb
    from chromadb.config import Settings
    RAG_AVAILABLE = True
except ImportError as e:
    logger.warning(f"RAG dependencies missing (docling/chromadb): {e}. File upload disabled.")
except Exception as e:
    logger.warning(f"RAG initialization failed: {e}. File upload disabled.")

# --- BeeAI Framework Imports ---
from beeai_framework.agents.requirement import RequirementAgent
from beeai_framework.agents.requirement.requirements.conditional import ConditionalRequirement
from beeai_framework.memory import UnconstrainedMemory
from beeai_framework.backend import ChatModel, ChatModelParameters
from beeai_framework.tools.think import ThinkTool
from beeai_framework.tools.search.wikipedia import WikipediaTool
from beeai_framework.emitter import Emitter, EventMeta
from beeai_framework.middleware.trajectory import GlobalTrajectoryMiddleware
from beeai_framework.tools import Tool
from beeai_framework.tools.weather import OpenMeteoTool
from beeai_framework.tools.search.duckduckgo import DuckDuckGoSearchTool

# --- OpenAI Client for Embeddings ---
OPENAI_AVAILABLE = False
try:
    from openai import AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError as e:
    logger.warning(f"OpenAI SDK missing: {e}. Embeddings disabled.")
except Exception as e:
    logger.warning(f"OpenAI Client init failed: {e}. Embeddings disabled.")

gpu_semaphore = asyncio.Semaphore(1)

# --- RAG Configuration ---
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50
TOP_K_RESULTS = 5
MAX_CONTEXT_LENGTH = 6000  # Safety limit for RAG context

# Session-based document stores: session_id -> {collection, files_info}
session_stores: dict[str, dict] = {}
sessions_lock = asyncio.Lock()

# Initialize RAG components only if dependencies are available
chroma_client = None
embedding_client = None
doc_converter = None
text_splitter = None
SUPPORTED_FORMATS = {}

if RAG_AVAILABLE and OPENAI_AVAILABLE:
    try:
        # ChromaDB client (persistent storage)
        chroma_client = chromadb.Client(Settings(
            anonymized_telemetry=False,
            allow_reset=True
        ))

        # OpenAI-compatible client for Ollama embeddings
        embedding_client = AsyncOpenAI(
            api_key=os.environ["OPENAI_API_KEY"],
            base_url=os.environ["OPENAI_BASE_URL"]
        )

        # Document converter for multiple formats
        doc_converter = DocumentConverter()

        # Text splitter for chunking
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            length_function=len,
            separators=["\n\n", "\n", ". ", " ", ""]
        )

        # Supported file formats
        SUPPORTED_FORMATS = {
            ".pdf": InputFormat.PDF,
            ".docx": InputFormat.DOCX,
            ".doc": InputFormat.DOCX,
            ".pptx": InputFormat.PPTX,
            ".xlsx": InputFormat.XLSX,
            ".html": InputFormat.HTML,
            ".md": InputFormat.MD,
            ".txt": InputFormat.MD,
            ".csv": InputFormat.CSV,
            ".png": InputFormat.IMAGE,
            ".jpg": InputFormat.IMAGE,
            ".jpeg": InputFormat.IMAGE,
        }
    except Exception as e:
        logger.error(f"RAG Setup Error: {e}")
        RAG_AVAILABLE = False


async def get_or_create_session_store(session_id: str) -> dict:
    """Get or create a ChromaDB collection for a session."""
    if not RAG_AVAILABLE or chroma_client is None:
        raise RuntimeError("RAG system not available")
    
    async with sessions_lock:
        if session_id not in session_stores:
            # Basic sanitization of session_id for collection name
            safe_id = hashlib.sha256(session_id.encode()).hexdigest()[:16]
            collection_name = f"session_{safe_id}"
            try:
                collection = chroma_client.get_or_create_collection(
                    name=collection_name,
                    metadata={"hnsw:space": "cosine"}
                )
            except Exception:
                # If collection exists with different settings, delete and recreate
                try:
                    chroma_client.delete_collection(collection_name)
                except Exception:
                    pass
                collection = chroma_client.create_collection(
                    name=collection_name,
                    metadata={"hnsw:space": "cosine"}
                )
            session_stores[session_id] = {
                "collection": collection,
                "files": {},  # filename -> {id, chunks_count, added_at}
                "lock": asyncio.Lock()
            }
        return session_stores[session_id]


async def get_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embeddings using Ollama via OpenAI-compatible API."""
    try:
        response = await embedding_client.embeddings.create(
            input=texts,
            model=EMBEDDING_MODEL
        )
        return [item.embedding for item in response.data]
    except Exception as e:
        logger.error(f"Embedding error: {e}")
        raise


async def extract_document_text(file_path: Path) -> str:
    """Extract text from a document using docling."""
    try:
        result = doc_converter.convert(str(file_path))
        return result.document.export_to_markdown()
    except Exception as e:
        logger.error(f"Document extraction error: {e}")
        
        # Fallback: ONLY try reading as plain text for text-based extensions
        text_extensions = {'.txt', '.md', '.csv', '.json', '.xml', '.html', '.htm', '.log'}
        if file_path.suffix.lower() in text_extensions:
            try:
                return file_path.read_text(encoding="utf-8", errors="ignore")
            except Exception as fallback_err:
                logger.warning(f"Fallback text read failed: {fallback_err}")
        
        raise ValueError(f"Could not extract text from {file_path.name}: {e}")


async def process_and_store_document(
    session_id: str,
    filename: str,
    content: bytes
) -> dict:
    """Process a document and store its chunks in the session's vector store."""
    store = await get_or_create_session_store(session_id)
    collection = store["collection"]

    # Determine file format
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported file format: {suffix}. Supported: {list(SUPPORTED_FORMATS.keys())}")

    # Save to temporary file for docling processing
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        # Extract text
        text = await extract_document_text(tmp_path)
        if not text.strip():
            raise ValueError("No text could be extracted from the document")

        # Split into chunks
        chunks = text_splitter.split_text(text)
        if not chunks:
            raise ValueError("Document produced no chunks after splitting")

        # Generate embeddings
        embeddings = await get_embeddings(chunks)

        # Generate unique IDs for chunks
        doc_id = hashlib.sha256(f"{session_id}:{filename}".encode()).hexdigest()[:12]
        chunk_ids = [f"{doc_id}_chunk_{i}" for i in range(len(chunks))]

        async with store["lock"]:
            # Remove existing chunks for this file (if re-uploading)
            existing_ids = [id for id in chunk_ids if id in [item for item in store["files"].get(filename, {}).get("chunk_ids", [])]]
            if existing_ids:
                try:
                    collection.delete(ids=existing_ids)
                except Exception:
                    pass

            # Add to ChromaDB
            collection.add(
                ids=chunk_ids,
                embeddings=embeddings,
                documents=chunks,
                metadatas=[{"filename": filename, "chunk_index": i} for i in range(len(chunks))]
            )

            # Update session store info
            store["files"][filename] = {
                "doc_id": doc_id,
                "chunk_ids": chunk_ids,
                "chunks_count": len(chunks),
                "text_length": len(text)
            }

        return {
            "filename": filename,
            "chunks": len(chunks),
            "text_length": len(text),
            "status": "success"
        }
    finally:
        # Cleanup temp file
        try:
            tmp_path.unlink()
        except Exception:
            pass


async def retrieve_context(session_id: str, query: str) -> tuple[str, dict]:
    """
    Retrieve relevant context from the session's vector store.
    Returns: (context_string, source_metadata)
    """
    empty_result = ("", {"total_chunks": 0, "sources": []})

    if not RAG_AVAILABLE:
        return empty_result

    if session_id not in session_stores:
        return empty_result

    store = session_stores[session_id]
    collection = store["collection"]

    if collection.count() == 0:
        return empty_result

    try:
        # Generate query embedding
        query_embedding = (await get_embeddings([query]))[0]

        # Search for relevant chunks (include distances for relevance scores)
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=min(TOP_K_RESULTS, collection.count()),
            include=["documents", "metadatas", "distances"]
        )

        if not results["documents"] or not results["documents"][0]:
            return empty_result

        # Track sources and their scores
        source_scores: dict[str, list[float]] = {}
        context_parts = []

        for doc, metadata, distance in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0]
        ):
            source = metadata.get("filename", "unknown")
            # Convert distance to similarity score (cosine: 1 - distance/2)
            score = round(1 - (distance / 2), 2)

            if source not in source_scores:
                source_scores[source] = []
            source_scores[source].append(score)

            context_parts.append(f"[Source: {source}]\n{doc}")

        # Build source metadata
        sources = [
            {"filename": fname, "chunks": len(scores), "scores": scores}
            for fname, scores in source_scores.items()
        ]
        sources.sort(key=lambda x: max(x["scores"]), reverse=True)

        metadata = {
            "total_chunks": len(context_parts),
            "sources": sources
        }

        return "\n\n---\n\n".join(context_parts), metadata
    except Exception as e:
        logger.error(f"Context retrieval error: {e}")
        return empty_result


# --- Lifespan Manager (Start/Stop Events) ---
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup Code
    logger.info("🚀 Server startet. GPU Semaphore initialisiert.")
    yield
    # Shutdown Code (Ressourcen aufräumen)
    logger.info("🛑 Server fährt herunter.")

# FastAPI App initialisieren
app = FastAPI(title="BeeAI Analyst", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5000"],
    allow_credentials=True,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)

class QueryRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=1000, description="Die Analyse-Anfrage")
    session_id: str = Field(default=None, max_length=50)

# Globales LLM Objekt (Einmalig initiiert)
llm = ChatModel.from_name(
    "openai:gemma-agent", 
    ChatModelParameters(temperature=0.1),
    tool_choice_support={"auto", "none"}
)

def fast_serialize(obj):
    clean = to_jsonable_python(obj, fallback=str)
    return orjson.dumps(clean).decode('utf-8')

# ------------------------------------------------------------------
# Async Agent Worker (Korrigiert)
# ------------------------------------------------------------------
async def run_agent(user_query: str, msg_queue: asyncio.Queue, session_id: Optional[str] = None):
    """
    Läuft als Async Task. Kein Threading mehr, kein 'asyncio.run' intern!
    Supports RAG context retrieval when session_id is provided.
    """

    # Der Listener wird vom Framework SYNCHRON aufgerufen.
    # Da wir in eine Async Queue schreiben wollen, müssen wir 'put_nowait' nutzen
    # oder 'loop.call_soon_threadsafe' (aber put_nowait reicht hier meist).
    def queue_listener(data: Any, event: EventMeta):
        if data is None: return
        if isinstance(data, dict) and data.get("output") == "OK": return

        if "Tool" in str(type(event.creator)):
            event_type = "start" if event.name == "start" else "finish"
            if event.name == "error": event_type = "error"
            source_name = getattr(event.creator, "name", "System")

            payload = {
                "type": "log",
                "source": source_name,
                "event": event_type,
                "data": data
            }
            try:
                json_str = fast_serialize(payload)
                msg_queue.put_nowait(json_str)
            except asyncio.QueueFull:
                pass

    agent = None

    try:
        # Retrieve RAG context if session has uploaded documents
        rag_context = ""
        rag_metadata = {"total_chunks": 0, "sources": []}
        if session_id:
            rag_context, rag_metadata = await retrieve_context(session_id, user_query)

        # Truncate RAG context to prevent context overflow (Safety Feature)
        if len(rag_context) > MAX_CONTEXT_LENGTH:
            rag_context = rag_context[:MAX_CONTEXT_LENGTH] + "\n...[TRUNCATED DUE TO LENGTH]..."
            logger.warning(f"RAG context truncated for session {session_id} (exceeded {MAX_CONTEXT_LENGTH} chars)")

        # Build enhanced instructions with RAG context
        enhanced_instructions = SYSTEM_INSTRUCTIONS
        if rag_context:
            enhanced_instructions = f"""{SYSTEM_INSTRUCTIONS}

IMPORTANT - UPLOADED DOCUMENT CONTEXT:
The user has uploaded documents. Use the following relevant excerpts from their documents to inform your analysis.
Always cite the source when using information from these documents.

--- DOCUMENT EXCERPTS ---
{rag_context}
--- END DOCUMENT EXCERPTS ---

When answering, prioritize information from the uploaded documents when relevant to the query."""

            # Notify about RAG context being used (with detailed source info)
            rag_msg = {
                "type": "log",
                "source": "RAG",
                "event": "start",
                "data": {
                    "input": {
                        "context_length": len(rag_context),
                        "total_chunks": rag_metadata["total_chunks"],
                        "sources": rag_metadata["sources"]
                    }
                }
            }
            await msg_queue.put(fast_serialize(rag_msg))

        agent = RequirementAgent(
            llm=llm,
            tools=[ThinkTool(),DuckDuckGoSearchTool(), WikipediaTool(),OpenMeteoTool()],
            memory=UnconstrainedMemory(),
            instructions=enhanced_instructions,
            middlewares=[GlobalTrajectoryMiddleware(included=[Tool])],
            requirements=[
                ConditionalRequirement(ThinkTool, force_at_step=1, min_invocations=1, max_invocations=4, consecutive_allowed=False),
                ConditionalRequirement(DuckDuckGoSearchTool, only_after=[ThinkTool], min_invocations=0, max_invocations=1),
                ConditionalRequirement(WikipediaTool, only_after=[ThinkTool], min_invocations=0, max_invocations=1),
                ConditionalRequirement(OpenMeteoTool, only_after=[ThinkTool], min_invocations=0, max_invocations=1)
            ]
        )

        # Use the agent's specific emitter instead of the global root emitter
        if hasattr(agent, "emitter"):
            agent.emitter.on("*.*", queue_listener)
        else:
             logger.warning("Agent does not have an emitter property. Logging may be incomplete.")

        start_msg = {"type": "status", "text": "Agent analysiert Anfrage..."}
        await msg_queue.put(fast_serialize(start_msg))
        # Hier WICHTIG: await agent.run() direkt aufrufen
        result = await agent.run(user_query)
        
        final_text = result.last_message.text if result.last_message else "Keine Antwort."
        end_msg = {"type": "answer", "text": final_text}
        await msg_queue.put(fast_serialize(end_msg))
        
    except asyncio.CancelledError:
        # Kein Log nötig, Task stirbt einfach
        raise
    except Exception as e:
        logger.error(f"Agent Error: {e}")
        err_msg = {"type": "error", "text": "An internal error occurred."}
        await msg_queue.put(fast_serialize(err_msg))
    finally:
        if agent and hasattr(agent, "emitter"):
            agent.emitter.off("*.*", queue_listener)
        
        # None ist das Signal zum Beenden, das muss kein String sein
        await msg_queue.put(None)

# ------------------------------------------------------------------
# FastAPI Routes
# ------------------------------------------------------------------

@app.post('/upload')
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form(...)
):
    """Upload a document for RAG processing."""
    if not RAG_AVAILABLE:
        return JSONResponse(
            status_code=503,
            content={"error": "RAG system not available. Please install: pip install docling chromadb langchain-text-splitters openai"}
        )

    if not session_id:
        return JSONResponse(
            status_code=400,
            content={"error": "session_id is required"}
        )

    try:
        # Sanitize filename to prevent path traversal
        safe_filename = file.filename.replace("\\", "/").split("/")[-1]
        
        # Read file in chunks to enforce size limit
        MAX_SIZE = 50 * 1024 * 1024
        content = bytearray()
        
        while True:
            chunk = await file.read(1024 * 1024)  # Read 1MB chunks
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > MAX_SIZE:
                return JSONResponse(
                    status_code=400,
                    content={"error": "File too large. Maximum size is 50MB."}
                )

        result = await process_and_store_document(
            session_id=session_id,
            filename=safe_filename,
            content=bytes(content)
        )
        return JSONResponse(content=result)
    except ValueError as e:
        return JSONResponse(
            status_code=400,
            content={"error": str(e)}
        )
    except Exception as e:
        logger.error(f"Upload error: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": "Processing failed due to an internal error."}
        )


@app.get('/files/{session_id}')
async def list_session_files(session_id: str):
    """List all uploaded files for a session."""
    if session_id not in session_stores:
        return JSONResponse(content={"files": []})

    files_info = []
    for filename, info in session_stores[session_id]["files"].items():
        files_info.append({
            "filename": filename,
            "chunks": info["chunks_count"],
            "text_length": info["text_length"]
        })
    return JSONResponse(content={"files": files_info})


@app.delete('/files/{session_id}/{filename}')
async def delete_session_file(session_id: str, filename: str):
    """Delete a specific file from the session's vector store."""
    if session_id not in session_stores:
        return JSONResponse(
            status_code=404,
            content={"error": "Session not found"}
        )

    store = session_stores[session_id]
    if filename not in store["files"]:
        return JSONResponse(
            status_code=404,
            content={"error": "File not found"}
        )

    try:
        async with store["lock"]:
            # Delete chunks from ChromaDB
            chunk_ids = store["files"].get(filename, {}).get("chunk_ids", [])
            if chunk_ids:
                store["collection"].delete(ids=chunk_ids)

            # Remove from files dict
            del store["files"][filename]
        return JSONResponse(content={"status": "deleted", "filename": filename})
    except Exception as e:
        logger.error(f"Delete failed: {e}")
        return JSONResponse(
            status_code=500,
            content={"error": "Delete failed due to an internal error."}
        )


@app.get('/rag-status')
async def rag_status():
    """Check if RAG system is available."""
    return JSONResponse(content={
        "available": RAG_AVAILABLE,
        "embedding_model": EMBEDDING_MODEL if RAG_AVAILABLE else None,
        "supported_formats": list(SUPPORTED_FORMATS.keys()) if RAG_AVAILABLE else []
    })


@app.post('/stream')
async def stream_endpoint(request: Request, body: QueryRequest):
    # 1. Semaphore Check: Ist die GPU frei?
    if gpu_semaphore.locked():
        # Optional: Sofort ablehnen oder warten lassen.
        # Wir lassen ihn warten, senden aber Info an Client wenn möglich.
        pass

    msg_queue = asyncio.Queue()

    async def run_guarded_agent():
        # Hier holen wir uns den "GPU Token"
        async with gpu_semaphore:
            await run_agent(body.query, msg_queue, body.session_id)

    # Task starten
    agent_task = asyncio.create_task(run_guarded_agent())

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            while True:
                if await request.is_disconnected():
                    agent_task.cancel()
                    break

                try:
                    # Wir holen den String aus der Queue
                    msg_str = await asyncio.wait_for(msg_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                
                # Abbruchbedingung (None ist kein String)
                if msg_str is None:
                    break
                
                # WICHTIG: Hier KEIN dumps mehr! msg_str ist schon JSON-Text.
                yield f"data: {msg_str}\n\n"
                
        except Exception:
            agent_task.cancel()

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.get("/", response_class=HTMLResponse)
async def home():
    return HTML_TEMPLATE

# Startbefehl für die Konsole (falls als main ausgeführt)
if __name__ == "__main__":
    # log_level="error" unterdrückt Standard-Logs, ähnlich wie bei Flask vorher
    print(f"Server ready at http://127.0.0.1:5000/")
    uvicorn.run(app, host="127.0.0.1", port=5000, log_level="error")
