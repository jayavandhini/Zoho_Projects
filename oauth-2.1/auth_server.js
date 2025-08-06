const express = require('express');
const crypto = require('crypto');
const session = require('express-session');
const path = require('path');
const sqlite3 = require('sqlite3').verbose();

const app = express();
const PORT = process.env.PORT || 3000;
const DB_PATH = path.join(__dirname, 'clients.db');
const db = new sqlite3.Database(DB_PATH, (err) => {
    if (err) return console.error('DB Connection Error:', err.message);
    console.log('Connected to SQLite database');
});

const clients = {};
db.serialize(() => {
    db.run(`CREATE TABLE IF NOT EXISTS clients (
        client_id TEXT PRIMARY KEY,
        client_name TEXT,
        redirect_uris TEXT,
        grant_types TEXT,
        response_types TEXT,
        token_endpoint_auth_method TEXT,
        scope TEXT
    )`);

    db.run(`CREATE TABLE IF NOT EXISTS tokens (
        access_token TEXT PRIMARY KEY,
        client_id TEXT,
        username TEXT,
        refresh_token TEXT,
        scope TEXT,
        expires_at INTEGER
    )`);

    db.all("SELECT * FROM clients", [], (err, rows) => {
        if (err) return console.error('DB Read Error:', err.message);
        rows.forEach(row => {
            clients[row.client_id] = {
                client_id: row.client_id,
                client_name: row.client_name,
                redirect_uris: JSON.parse(row.redirect_uris),
                grant_types: JSON.parse(row.grant_types),
                response_types: JSON.parse(row.response_types),
                token_endpoint_auth_method: row.token_endpoint_auth_method,
                scope: row.scope
            };
        });
        console.log('Loaded clients from DB:', Object.keys(clients));
    });
});

app.use(express.urlencoded({ extended: true }));
app.use(express.json());
app.use((req, res, next) => {
    res.header('Access-Control-Allow-Origin', '*');
    res.header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
    res.header('Access-Control-Allow-Headers', 'Origin, X-Requested-With, Content-Type, Accept, Authorization');
    if (req.method === 'OPTIONS') {
        res.sendStatus(200);
    } else {
        next();
    }
});
app.use(session({ secret: 'secret123', resave: false, saveUninitialized: true }));
app.set('view engine', 'ejs');
app.set('views', path.join(__dirname, 'views'));

const codes = {};

setInterval(() => {
    const now = Date.now();
    Object.keys(codes).forEach(code => {
        if (now - codes[code].created_at > 600000) delete codes[code];
    });
}, 300000);

app.post('/register', (req, res) => {
    console.log(`[DEBUG] /register called `);
    const { 
        client_name, 
        redirect_uris, 
        grant_types = ['authorization_code', 'refresh_token'], 
        response_types = ['code'],  
        scope = 'openid profile',
        token_endpoint_auth_method,
    } = req.body;

    db.all("SELECT * FROM clients ORDER BY client_id", [], (err, rows) => {
    if (err) return console.error('Error fetching clients:', err.message);
    console.log('before client registration');
    console.log('Registered clients:', rows);
    });
    


    if (!client_name||!redirect_uris || !Array.isArray(redirect_uris) || redirect_uris.length === 0) {
        return res.status(400).json({ 
            error: 'invalid_request',
            error_description: 'Missing required parameters' 
        });
    }

    for (const uri of redirect_uris) {
        try {
            new URL(uri);
        } catch (error) {
            return res.status(400).json({
                error: 'invalid_redirect_uri',
                error_description: `Invalid redirect URI: ${uri}`
            });
        }
    }

    const client_id = crypto.randomUUID();
    
    const client = {
        client_id,
        client_name: client_name || `Client-${client_id.substring(0, 8)}`,
        redirect_uris,
        grant_types,
        response_types,
        token_endpoint_auth_method, 
        scope,
    };

    clients[client_id] = client;

    db.run(`INSERT INTO clients VALUES (?, ?, ?, ?, ?, ?, ?)`, [
        client_id,
        client.client_name,
        JSON.stringify(redirect_uris),
        JSON.stringify(grant_types),
        JSON.stringify(response_types),
        token_endpoint_auth_method || 'none',
        scope,
    ], (err) => {
        if (err) {
            console.error('Client registration error:', err.message);
            return res.status(500).json({ 
                error: 'server_error',
                error_description: 'Failed to register client' 
            });
        }
        
        res.status(201).json({
            client_id,
            client_name: client.client_name,
            redirect_uris,
            grant_types,
            response_types,
            token_endpoint_auth_method: token_endpoint_auth_method || 'none',
            scope,
                });
    });

    db.all("SELECT * FROM clients ORDER BY client_id", [], (err, rows) => {
    if (err) return console.error('Error fetching clients:', err.message);
    console.log('After client registration');
    console.log('Registered clients:', rows);
    });

});


app.get('/authorize', (req, res) => {
    const { response_type, client_id, redirect_uri, code_challenge, code_challenge_method, scope, state } = req.query;
    
    // RFC 6749 Section 4.1.2.1 - Error Response
    // If redirect_uri is missing, invalid, or mismatching, OR client_id is missing/invalid
    // the authorization server SHOULD inform the resource owner and MUST NOT redirect
    
    if (!client_id) {
        return res.status(400).send('Bad Request: Missing client_id parameter');
    }

    const client = clients[client_id];
    if (!client) {
        return res.status(400).send('Bad Request: Invalid client_id');
    }

    if (!redirect_uri) {
        return res.status(400).send('Bad Request: Missing redirect_uri parameter');
    }

    // Validate redirect_uri against registered URIs
    if (!client.redirect_uris.includes(redirect_uri)) {
        return res.status(400).send('Bad Request: Invalid redirect_uri - not registered for this client');
    }

    // Now we have a valid redirect_uri, so we can redirect errors to the client
    // All subsequent errors should be redirected to the client with proper error codes
    
    // Validate response_type - RFC 6749 Section 3.1.1
    if (!response_type) {
        const errorUrl = new URL(redirect_uri);
        errorUrl.searchParams.append('error', 'invalid_request');
        errorUrl.searchParams.append('error_description', 'Missing response_type parameter');
        if (state) errorUrl.searchParams.append('state', state);
        return res.redirect(errorUrl.toString());
    }

    if (response_type !== 'code') {
        const errorUrl = new URL(redirect_uri);
        errorUrl.searchParams.append('error', 'unsupported_response_type');
        errorUrl.searchParams.append('error_description', 'Only authorization code flow is supported');
        if (state) errorUrl.searchParams.append('state', state);
        return res.redirect(errorUrl.toString());
    }

    // PKCE validation (RFC 7636) - if your server requires it
    // Note: PKCE is not part of RFC 6749, it's an extension
    if (code_challenge_method && code_challenge_method !== 'S256') {
        const errorUrl = new URL(redirect_uri);
        errorUrl.searchParams.append('error', 'invalid_request');
        errorUrl.searchParams.append('error_description', 'Only S256 code challenge method is supported');
        if (state) errorUrl.searchParams.append('state', state);
        return res.redirect(errorUrl.toString());
    }

    if (code_challenge_method === 'S256' && !code_challenge) {
        const errorUrl = new URL(redirect_uri);
        errorUrl.searchParams.append('error', 'invalid_request');
        errorUrl.searchParams.append('error_description', 'code_challenge is required when using S256 method');
        if (state) errorUrl.searchParams.append('state', state);
        return res.redirect(errorUrl.toString());
    }

    // Redirect URI validation (additional security checks)
    try {
        const url = new URL(redirect_uri);

        if (url.protocol === "https:") {
            // HTTPS is always allowed
        } else if (
            url.protocol === "http:" &&
            (url.hostname === "localhost" || url.hostname === "127.0.0.1")
        ) {
            // HTTP is allowed only for localhost
        } else if (url.protocol.match(/^[a-zA-Z][a-zA-Z0-9+.-]*:$/)) {
            // Custom schemes (like systemprompt://) are allowed for native apps
        } else {
            throw new Error("Invalid protocol");
        }
    } catch (error) {
        const errorUrl = new URL(redirect_uri);
        errorUrl.searchParams.append('error', 'invalid_request');
        errorUrl.searchParams.append('error_description', 'Invalid redirect URI: must use HTTPS, localhost HTTP, or custom scheme');
        if (state) errorUrl.searchParams.append('state', state);
        return res.redirect(errorUrl.toString());
    }

    // Validate scope if provided (RFC 6749 Section 3.3)
    if (scope) {
        // Basic scope validation - customize based on your server's supported scopes
        const requestedScopes = scope.split(' ');
        const supportedScopes = ['read', 'write', 'profile']; // Define your supported scopes
        
        const invalidScopes = requestedScopes.filter(s => !supportedScopes.includes(s));
        if (invalidScopes.length > 0) {
            const errorUrl = new URL(redirect_uri);
            errorUrl.searchParams.append('error', 'invalid_scope');
            errorUrl.searchParams.append('error_description', `Unsupported scope(s): ${invalidScopes.join(', ')}`);
            if (state) errorUrl.searchParams.append('state', state);
            return res.redirect(errorUrl.toString());
        }
    }

    // Store the OAuth request in session for later use
    req.session.oauthRequest = { 
        client_id, 
        redirect_uri, 
        code_challenge, 
        code_challenge_method, 
        scope,
        state 
    };

    // If user is already authenticated, go to consent screen
    if (req.session.user) {
        return res.redirect('/consent');
    }

    // Otherwise, show login screen
    res.render('login');
});


app.post('/login', (req, res) => {
    const { username } = req.body;
    if (!username) return res.status(400).send("Username required");
    req.session.user = { username };
    res.redirect('/consent');
});

app.get('/consent', (req, res) => {
    const { user, oauthRequest } = req.session;
    if (!user || !oauthRequest) return res.redirect('/authorize');
    const client = clients[oauthRequest.client_id];
    res.render('consent', { user, client_name: client.client_name });
});

app.post('/consent', (req, res) => {
    const { decision } = req.body;
    const { user, oauthRequest } = req.session;
    const { client_id, redirect_uri, code_challenge, code_challenge_method, state, scope } = oauthRequest;

    if (decision !== 'approve') {
        const url = new URL(redirect_uri);
        url.searchParams.set('error', 'access_denied');
        if (state) url.searchParams.set('state', state);
        return res.redirect(url.toString());
    }

    const code = crypto.randomBytes(16).toString('hex');

    codes[code] = {
        client_id,
        redirect_uri,
        code_challenge,
        code_challenge_method,
        user,
        scope: scope || 'openid profile',
        created_at: Date.now()
    };

    const url = new URL(redirect_uri);
    url.searchParams.set('code', code);
    if (state) url.searchParams.set('state', state);
    res.redirect(url.toString());
});


app.get('/logout', (req, res) => {
    req.session.destroy((err) => {
        if (err) {
            console.error('Session destroy error:', err);
            return res.status(500).send('Could not log out');
        }
        res.clearCookie('connect.sid'); 
        res.send('Logged out successfully. You can now <a href="/authorize">login as a different user</a>');
    });
});

app.post('/logout', (req, res) => {
    req.session.destroy((err) => {
        if (err) {
            console.error('Session destroy error:', err);
            return res.status(500).json({ error: 'Could not log out' });
        }
        res.clearCookie('connect.sid');
        res.json({ message: 'Logged out successfully' });
    });
});

app.get('/debug-session', (req, res) => {
    res.json({
        sessionID: req.sessionID,
        user: req.session.user || 'No user logged in',
        oauthRequest: req.session.oauthRequest || 'No OAuth request'
    });
});

app.post('/token', express.urlencoded({ extended: true }), (req, res) => {
    console.log('[DEBUG] /token hit with grant_type:', req.body.grant_type);
    db.all(`SELECT * FROM tokens 
        WHERE expires_at > strftime('%s','now') * 1000 
        ORDER BY expires_at DESC`, [], (err, rows) => {
    if (err) return console.error('Error fetching tokens:', err.message);
    console.log('Active tokens:', rows);
    });

    const { grant_type, code, code_verifier, redirect_uri, client_id, refresh_token } = req.body;
    const expires_in = 3600;
    const client = clients[client_id];
    if (!client) return res.status(401).send('Unknown client');
    

    if (grant_type === 'authorization_code') {
        const authCode = codes[code];
        if (!authCode || authCode.client_id !== client_id || authCode.redirect_uri !== redirect_uri) return res.status(400).json({ error: 'invalid_grant' });
        if (Date.now() - authCode.created_at > 600000) return res.status(400).json({ error: 'expired_code' });

        const expected = base64urlencode(crypto.createHash('sha256').update(code_verifier).digest());
        if (authCode.code_challenge !== expected) return res.status(400).json({ error: 'invalid_grant', error_description: 'PKCE verification failed' });

        const access_token = crypto.randomBytes(32).toString('hex');
        const new_refresh_token = crypto.randomBytes(32).toString('hex');
        const expires_at = Date.now() + expires_in * 1000;
    
        db.run(`INSERT INTO tokens VALUES (?, ?, ?, ?, ?, ?)`, [
            access_token,
            client_id,
            authCode.user.username,
            new_refresh_token,
            authCode.scope,
            expires_at
        ], (err) => {
            if (err) console.error("Token save error:", err.message);
        });

        delete codes[code];
        res.json({ access_token, token_type: 'Bearer', refresh_token: new_refresh_token, scope: authCode.scope, expires_in });
    }
    else if (grant_type === 'refresh_token') {  
        db.get("SELECT * FROM tokens WHERE refresh_token = ?", [refresh_token], (err, row) => {
            if (err || !row) {
                return res.status(400).json({ error: 'invalid_grant' });
            }
            
            const new_access_token = crypto.randomBytes(32).toString('hex');
            const new_refresh_token = crypto.randomBytes(32).toString('hex');
            const expires_at = Date.now() + expires_in * 1000;
            
            db.run(`UPDATE tokens SET access_token = ?, refresh_token = ?, expires_at = ? WHERE refresh_token = ?`, 
                [new_access_token, new_refresh_token, expires_at, refresh_token], (err) => {
                if (err) console.error("Token refresh error:", err.message);
            });
            
            res.json({ 
                access_token: new_access_token, 
                token_type: 'Bearer', 
                refresh_token: new_refresh_token, 
                expires_in 
            });
        });
    }
    else {
        res.status(400).json({ error: 'unsupported_grant_type' });
    }
});

app.post('/introspect', express.urlencoded({ extended: true }), (req, res) => {
    const { token} = req.body;
    
    console.log(`[DEBUG] Introspection request -  token: ${token}`);
    db.all(`SELECT * FROM tokens 
        WHERE expires_at > strftime('%s','now') * 1000 
        ORDER BY expires_at DESC`, [], (err, rows) => {
    if (err) return console.error('Error fetching tokens:', err.message);
    console.log('Active tokens:', rows);
    });


    
    db.get("SELECT * FROM tokens WHERE access_token = ?", [token], (err, row) => {
        console.log(`[DEBUG] DB query error:`, err);
        console.log(`[DEBUG] Token row found:`, row);
        console.log(`[DEBUG] Current time: ${Date.now()}`);
        console.log(`[DEBUG] Token expires at: ${row?.expires_at}`);
        
        if (err) {
            console.log(`[DEBUG] Database error during introspection`);
            return res.status(500).json({
                error: 'server_error',
                error_description: 'Internal server error'
            });
        }
        
        if (!row) {
            console.log('[DEBUG] No token found in DB for this access token');
            return res.status(401)
                .set('WWW-Authenticate', 'Bearer error="invalid_token", error_description="Token not found"')
                .json({ error: 'invalid_token', error_description: 'Token not found' });
        }

        if (row.expires_at < Date.now()) {
            console.log(`[DEBUG] Token expired at ${row.expires_at}`);
            return res.status(401)
                .set('WWW-Authenticate', 'Bearer error="invalid_token", error_description="Token expired"')
                .json({ error: 'invalid_token', error_description: 'The access token has expired' });
        }
        
        
        console.log(`[DEBUG] Token is active for user: ${row.username}`);
        
        const exp = Math.floor(row.expires_at / 1000); 
        const iat = Math.floor((row.expires_at - 3600000) / 1000); 
        
        res.json({
            active: true,
            sub: row.username,             
            client_id: row.client_id,       
            exp: exp,                       
            iat: iat,                       
            scope: row.scope || '',         
            token_type: 'Bearer'            
        });
    });
});



function base64urlencode(buffer) {
    return buffer.toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

app.listen(PORT, () => {
    console.log(`Auth server running at http://localhost:${PORT}`);
});