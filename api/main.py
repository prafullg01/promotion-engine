"""FastAPI application entry point"""
import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from store.database import init_pool, run_migrations, close_pool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan - startup and shutdown"""
    replica_id = os.getenv("REPLICA_ID", "unknown")
    logger.info(f"Starting {replica_id}...")
    
    # Initialize database
    init_pool()
    run_migrations()
    
    logger.info(f"{replica_id} ready")
    
    yield
    
    # Shutdown
    logger.info(f"Shutting down {replica_id}...")
    close_pool()


app = FastAPI(title="Promotion Engine", version="1.0.0", lifespan=lifespan)

# Include routes
from api.routes import router
app.include_router(router)


@app.get("/health")
async def health():
    """Health check endpoint"""
    return {"status": "ok", "replica": os.getenv("REPLICA_ID", "unknown")}


@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "service": "Promotion and Pricing Engine",
        "version": "1.0.0",
        "replica": os.getenv("REPLICA_ID", "unknown")
    }
