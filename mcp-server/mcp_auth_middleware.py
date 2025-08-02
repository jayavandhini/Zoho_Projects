from fastmcp.server.middleware import Middleware, MiddlewareContext
from starlette.exceptions import HTTPException  
from starlette.status import HTTP_401_UNAUTHORIZED
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import logging
import requests
import time

logger = logging.getLogger(__name__)

class AuthHeaderMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, auth_server_url: str):
        super().__init__(app)
        self.auth_server_url = auth_server_url

    async def validateToken(self, token: str) -> str | None:
        """
        Validate token using OAuth 2.0 Token Introspection (RFC 7662)
        Returns user ID (sub) if valid, None if invalid
        """
        try:
            # Introspect token via the auth server
            response = requests.post(
                f"{self.auth_server_url}/introspect",
                headers={ 'Content-Type': 'application/x-www-form-urlencoded' },
                data={ 'token': token }
            )

            print(f"[DEBUG] Token introspection response: {response.status_code}")

            if response.status_code != 200:
                print(f"[DEBUG] Token introspection failed with status: {response.status_code}")
                return None

            result = response.json()
            print(f"[DEBUG] Full introspection response: {result}")

            if not result.get("active", False):
                print(f"[DEBUG] Token marked as inactive by auth server")
                return None

            user_id = result.get("sub")
            if not user_id:
                print(f"[DEBUG] No 'sub' field in introspection response")
                return None

            print(f"[DEBUG] Token validation successful for user: {user_id}")
            return user_id

        except requests.RequestException as e:
            print(f"[ERROR] Token introspection request failed: {e}")
            return None
        except Exception as e:
            print(f"[ERROR] Token validation exception: {e}")
            return None

    async def dispatch(self, request, call_next):
        """Permits unauthenticated requests only for the metadata endpoint and the initialize method."""
        path = request.url.path
        
        # Allow unauthenticated access to well-known endpoints
        if path.startswith("/.well-known/") or "/.well-known/" in path:
            return await call_next(request)

        # Allow initialize method
        if request.method == "POST":
            try:
                body = await request.json()
                if body.get("method") == "initialize":
                    return await call_next(request) 
            except:
                pass

        # Check for Authorization header
        auth_header = request.headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            return JSONResponse(
                {"detail": "Missing or invalid Authorization header"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="mcp-server"'}
            )

        # Extract and validate token
        token = auth_header.split(" ")[1]
        print(f"[DEBUG] AuthHeaderMiddleware extracted token: {token}")
        
        user_id = await self.validateToken(token)
        if not user_id:
            return JSONResponse(
                {
                    "error": "invalid_token", 
                    "error_description": "The access token expired"
                },
                status_code=401,
                headers={
                    "WWW-Authenticate": 'Bearer error="invalid_token", error_description="The access token expired"'
                }
            )

        # Add user_id to request state for later use
        request.state.user_id = user_id
        return await call_next(request)


class TokenValidationMiddleware(Middleware):
    """
    This middleware now just extracts the user_id from the request state
    since token validation is handled at the HTTP level by AuthHeaderMiddleware
    """
    
    def __init__(self):
        # No longer needs auth_server_url since validation is done at HTTP level
        pass
    
    async def on_call_tool(self, ctx: MiddlewareContext, call_next):
        request = ctx.fastmcp_context.request_context.request
        
        # Get user_id from request state (set by AuthHeaderMiddleware)
        user_id = getattr(request.state, 'user_id', None)
        if user_id:
            print(f"[DEBUG] User ID available in tool context: {user_id}")
        
        return await call_next(ctx)

    async def on_list_tools(self, ctx: MiddlewareContext, call_next):
        request = ctx.fastmcp_context.request_context.request
        
        # Get user_id from request state (set by AuthHeaderMiddleware)
        user_id = getattr(request.state, 'user_id', None)
        if user_id:
            print(f"[DEBUG] User ID available in list_tools context: {user_id}")
        
        return await call_next(ctx)

    async def on_list_resources(self, ctx: MiddlewareContext, call_next):
        request = ctx.fastmcp_context.request_context.request
        
        # Get user_id from request state (set by AuthHeaderMiddleware)
        user_id = getattr(request.state, 'user_id', None)
        if user_id:
            print(f"[DEBUG] User ID available in list_resources context: {user_id}")
        
        return await call_next(ctx)

    async def on_list_prompts(self, ctx: MiddlewareContext, call_next):
        request = ctx.fastmcp_context.request_context.request
        
        # Get user_id from request state (set by AuthHeaderMiddleware)
        user_id = getattr(request.state, 'user_id', None)
        if user_id:
            print(f"[DEBUG] User ID available in list_prompts context: {user_id}")
        
        return await call_next(ctx)


__all__ = ["TokenValidationMiddleware","AuthHeaderMiddleware"]