pub mod keychain;

use thiserror::Error;

#[derive(Debug, Error)]
pub enum SecurityError {
    #[error("CSPRNG failure while generating IPC token: {0}")]
    RandomFailure(String),
}

/// Generates a 256-bit hex-encoded bearer token for authenticating localhost IPC.
pub fn generate_ipc_token() -> Result<String, SecurityError> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| SecurityError::RandomFailure(e.to_string()))?;
    let mut hex = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut hex, "{byte:02x}");
    }
    Ok(hex)
}

/// Constant-time equality comparison for IPC tokens.
pub fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff: u8 = 0;
    for (x, y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generates_64_char_unique_tokens() {
        let t1 = generate_ipc_token().expect("token 1");
        let t2 = generate_ipc_token().expect("token 2");
        assert_eq!(t1.len(), 64);
        assert_eq!(t2.len(), 64);
        assert_ne!(t1, t2);
    }

    #[test]
    fn constant_time_eq_verifies_exact_match() {
        assert!(constant_time_eq(b"secret-token", b"secret-token"));
        assert!(!constant_time_eq(b"secret-token", b"secret-tokeN"));
        assert!(!constant_time_eq(b"short", b"longer"));
    }
}
