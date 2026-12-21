import base64
import hashlib
import os


def generate_pkce_pair():
    """Generate a temporary RFC 7636 verifier/challenge pair for manual study."""
    verifier = base64.urlsafe_b64encode(os.urandom(40)).decode("ascii").rstrip("=")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    return verifier, challenge


if __name__ == "__main__":
    code_verifier, code_challenge = generate_pkce_pair()
    print(f"Code Verifier (temporary secret): {code_verifier}")
    print(f"Code Challenge: {code_challenge}")
