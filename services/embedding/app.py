"""Native CPU OpenAI-compatible embedding server for Apple Silicon hosts.

The model is loaded offline from the same read-only snapshot used by vLLM.
"""
from contextlib import asynccontextmanager
import asyncio
import threading
import time
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, Field

_model = None
_lock = threading.Lock()

@asynccontextmanager
async def lifespan(app):
    global _model
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(2)
    _model = SentenceTransformer('/models/embed', device='cpu', local_files_only=True, trust_remote_code=False)
    _model.max_seq_length = 512
    assert _model.get_sentence_embedding_dimension() == 384
    yield
    _model = None

app = FastAPI(lifespan=lifespan)

class EmbeddingRequest(BaseModel):
    model: Literal['embed'] = 'embed'
    input: str | list[str]
    encoding_format: Literal['float'] = 'float'

@app.get('/health')
def health():
    return {'status':'ok','model':'embed','dimensions':384,'backend':'sentence-transformers-native'}

@app.get('/v1/models')
def models():
    return {'object':'list','data':[{'id':'embed','object':'model','created':0,'owned_by':'local'}]}

@app.post('/v1/embeddings')
async def embeddings(body: EmbeddingRequest):
    texts = [body.input] if isinstance(body.input,str) else body.input
    def run():
        with _lock:
            vectors = _model.encode(texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False).tolist()
            count = int(_model.tokenize(texts)['attention_mask'].sum()) if texts else 0
            return vectors,count
    vectors,count = await asyncio.to_thread(run)
    return {'object':'list','model':'embed','data':[{'object':'embedding','index':i,'embedding':v} for i,v in enumerate(vectors)],'usage':{'prompt_tokens':count,'total_tokens':count}}
