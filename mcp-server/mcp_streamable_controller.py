from fastmcp import FastMCP
from mcp_auth_middleware import TokenValidationMiddleware, AuthHeaderMiddleware
import datetime
import pytz
import logging

logger = logging.getLogger(__name__)

class MCPStreamableController:
    
    def _register_tools(self):
        logger.info("Registering tools...")
        
        @self.mcp_server.tool()
        def current_datetime(timezone: str = "America/New_York") -> str:
            """Get the current datetime for a specific timezone"""
            print(f"[DEBUG] Got timezone: {timezone}")
            try:
                tz = pytz.timezone(timezone)
                now = datetime.datetime.now(tz)
                print(f"[DEBUG] Returning datetime: {now}")
                return now.strftime("%Y-%m-%d %H:%M:%S %Z")
            except Exception as e:
                print(f"[ERROR] Failed to process timezone: {e}")
                raise
        
        logger.info("Tools registered successfully")

    def _setup_server(self):
        logger.info("Setting up MCP server...")
        
        self.mcp_server = FastMCP(
            name="Date-Time MCP Server",
            instructions="Use the tool `current_datetime(timezone)` to get the time. Defaults to New York time.",
            auth=None,
            stateless_http=True
        )
        logger.info("FastMCP instance created")

        # Add MCP middleware (no longer needs auth_server_url)
        try:
            logger.info("Creating token validation middleware...")
            token_middleware = TokenValidationMiddleware()  # Removed auth_server_url parameter
            logger.info("Adding middleware to MCP server...")
            self.mcp_server.add_middleware(token_middleware)
            logger.info("Middleware added successfully")
        except Exception as e:
            logger.error(f"Failed to add middleware: {e}")
            raise

        # Register tools
        try:
            self._register_tools()
        except Exception as e:
            logger.error(f"Failed to register tools: {e}")
            raise

        # Get the HTTP app and add Starlette middleware
        try:
            logger.info("Creating HTTP app...")
            self.app = self.mcp_server.http_app(path="/")
            logger.info("Adding auth header middleware...")
            # Pass auth_server_url to AuthHeaderMiddleware
            self.app.add_middleware(AuthHeaderMiddleware, auth_server_url=self.auth_server_url)
            logger.info("Server setup complete")
        except Exception as e:
            logger.error(f"Failed to create HTTP app: {e}")
            raise

    def __init__(self, auth_server_url: str = "https://oauth-server-drc6.onrender.com"):
        logger.info(f"Initializing MCPStreamableController with auth_server_url: {auth_server_url}")
        self.auth_server_url = auth_server_url
        self.mcp_server = None
        try:
            self._setup_server()
            logger.info("MCPStreamableController initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize controller: {e}")
            raise