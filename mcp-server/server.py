from mcp_streamable_controller import MCPStreamableController
from fastapi import FastAPI, APIRouter
from fastapi.responses import JSONResponse
import uvicorn
import logging
import os
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp")

baseUrl = "https://oauth-server-drc6.onrender.com"

metadata_router = APIRouter()

@metadata_router.get("/.well-known/oauth-authorization-server/date-time-server")
async def oauth_metadata():
    return JSONResponse({
        "issuer": baseUrl,
        "authorization_endpoint": f"{baseUrl}/authorize",
        "token_endpoint": f"{baseUrl}/token",
        "token_introspection_endpoint": f"{baseUrl}/introspect", 
        "registration_endpoint": f"{baseUrl}/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "client_credentials", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "registration_endpoint_supported": "true",
    })

@metadata_router.get("/.well-known/oauth-protected-resource")
async def oauth_metadata():
    return JSONResponse({
        "resource": baseUrl,
        "authorization_servers": f"{baseUrl}/authorize",
        "scopes_supported": ["openid", "profile", "mcp:read", "mcp:tools", "mcp:prompts"],        "token_introspection_endpoint": f"{baseUrl}/introspect", 
        "bearer_methods_supported": ["header"],
        "resource_documentation": f"{baseUrl}/docs",
        "mcp_protocol_version": "2025-06-18",
        "resource_type": "oauth-authorization-server"
    })

class MCPServer:
    def __init__(self):
        auth_server_url = os.environ.get("AUTH_SERVER_URL", baseUrl)

        logger.info(f"Initializing MCP server with auth server: {auth_server_url}")
        
        self.controller = MCPStreamableController(
            auth_server_url=auth_server_url
        )

        self.fastapi_app = FastAPI(
            redirect_slashes=False, 
            debug=True,
            lifespan=self.controller.app.lifespan 
        )
        
        self.fastapi_app.include_router(metadata_router)
        self.fastapi_app.mount("/date-time-server/", self.controller.app)
                
    def run(self):
        host = os.environ.get("HOST", "0.0.0.0")
        port = int(os.environ.get("PORT", 4200))
        logger.info(f"MCP Server running on {host}:{port}")
        uvicorn.run(self.fastapi_app, host=host, port=port, log_level="debug")


if __name__ == "__main__":
    MCPServer().run()