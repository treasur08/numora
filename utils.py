import hashlib
import hmac
import random
import string

def generate_server_seed():
    return ''.join(random.choices(string.ascii_letters + string.digits, k=64))

def get_seed_hash(server_seed):
    return hashlib.sha256(server_seed.encode()).hexdigest()

def get_winning_number(server_seed, session_id):
    # Provably fair winning number generation
    # HMAC-SHA256(server_seed, session_id)
    combined = f"{server_seed}:{session_id}"
    hash_result = hmac.new(
        server_seed.encode(),
        str(session_id).encode(),
        hashlib.sha256
    ).hexdigest()
    
    # Convert first 8 chars of hash to int and get modulo 100 + 1
    number = int(hash_result[:8], 16) % 100 + 1
    return number
