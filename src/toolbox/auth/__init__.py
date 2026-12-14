"""Sign-in, roles and sessions for the SDA Toolbox API.

Passwords are stored only as salted scrypt hashes (passwords.py); a signed-in browser holds a random session
token whose SHA-256 is all the server keeps (service.py). AuthMiddleware (middleware.py) checks every request
against the role table in policy.py before it reaches a route.
"""
