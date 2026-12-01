use std::collections::HashMap;
use std::sync::RwLock;

use serde::{Deserialize, Serialize};
use thiserror::Error;

const KEYCHAIN_SERVICE: &str = "ai.ivy.desktop";
const ALLOWED_PROVIDERS: [&str; 3] = ["openai", "elevenlabs", "deepgram"];

#[derive(Debug, Error)]
pub enum KeychainError {
    #[error("Unsupported provider '{0}'")]
    UnsupportedProvider(String),
    #[error("Credential secret must not be empty")]
    EmptySecret,
    #[error("OS credential store error: {0}")]
    Backend(String),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProviderKeyStatus {
    pub provider: String,
    pub configured: bool,
    pub storage: &'static str,
}

pub trait SecretStore: Send + Sync {
    fn set_secret(&self, provider: &str, secret: &str) -> Result<(), KeychainError>;
    fn get_secret(&self, provider: &str) -> Result<Option<String>, KeychainError>;
    fn delete_secret(&self, provider: &str) -> Result<(), KeychainError>;
    fn backend_label(&self) -> &'static str;
}

pub fn validate_provider_id(provider: &str) -> Result<&'static str, KeychainError> {
    ALLOWED_PROVIDERS
        .into_iter()
        .find(|allowed| *allowed == provider)
        .ok_or_else(|| KeychainError::UnsupportedProvider(provider.to_string()))
}

pub fn allowed_providers() -> &'static [&'static str] {
    &ALLOWED_PROVIDERS
}

/// Production OS Keychain / Windows Credential Manager store via `keyring`.
pub struct OsKeyringStore;

impl SecretStore for OsKeyringStore {
    fn set_secret(&self, provider: &str, secret: &str) -> Result<(), KeychainError> {
        let valid = validate_provider_id(provider)?;
        let trimmed = secret.trim();
        if trimmed.is_empty() {
            return Err(KeychainError::EmptySecret);
        }
        let entry = keyring::Entry::new(KEYCHAIN_SERVICE, valid)
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        entry
            .set_password(trimmed)
            .map_err(|e| KeychainError::Backend(e.to_string()))
    }

    fn get_secret(&self, provider: &str) -> Result<Option<String>, KeychainError> {
        let valid = validate_provider_id(provider)?;
        let entry = keyring::Entry::new(KEYCHAIN_SERVICE, valid)
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        match entry.get_password() {
            Ok(secret) => Ok(Some(secret)),
            Err(keyring::Error::NoEntry) => Ok(None),
            Err(err) => Err(KeychainError::Backend(err.to_string())),
        }
    }

    fn delete_secret(&self, provider: &str) -> Result<(), KeychainError> {
        let valid = validate_provider_id(provider)?;
        let entry = keyring::Entry::new(KEYCHAIN_SERVICE, valid)
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        match entry.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(err) => Err(KeychainError::Backend(err.to_string())),
        }
    }

    fn backend_label(&self) -> &'static str {
        #[cfg(target_os = "macos")]
        {
            "macOS Keychain"
        }
        #[cfg(target_os = "windows")]
        {
            "Windows Credential Manager"
        }
        #[cfg(not(any(target_os = "macos", target_os = "windows")))]
        {
            "OS Secret Service"
        }
    }
}

/// Deterministic in-memory credential store for unit tests (avoids touching developer OS Keychain).
#[derive(Default)]
pub struct MemorySecretStore {
    entries: RwLock<HashMap<String, String>>,
}

impl SecretStore for MemorySecretStore {
    fn set_secret(&self, provider: &str, secret: &str) -> Result<(), KeychainError> {
        let valid = validate_provider_id(provider)?;
        let trimmed = secret.trim();
        if trimmed.is_empty() {
            return Err(KeychainError::EmptySecret);
        }
        let mut guard = self
            .entries
            .write()
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        guard.insert(valid.to_string(), trimmed.to_string());
        Ok(())
    }

    fn get_secret(&self, provider: &str) -> Result<Option<String>, KeychainError> {
        let valid = validate_provider_id(provider)?;
        let guard = self
            .entries
            .read()
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        Ok(guard.get(valid).cloned())
    }

    fn delete_secret(&self, provider: &str) -> Result<(), KeychainError> {
        let valid = validate_provider_id(provider)?;
        let mut guard = self
            .entries
            .write()
            .map_err(|e| KeychainError::Backend(e.to_string()))?;
        guard.remove(valid);
        Ok(())
    }

    fn backend_label(&self) -> &'static str {
        "In-Memory Test Store"
    }
}

pub fn list_provider_statuses(
    store: &dyn SecretStore,
) -> Result<Vec<ProviderKeyStatus>, KeychainError> {
    let mut results = Vec::with_capacity(ALLOWED_PROVIDERS.len());
    for provider in ALLOWED_PROVIDERS {
        let configured = store.get_secret(provider)?.is_some();
        results.push(ProviderKeyStatus {
            provider: provider.to_string(),
            configured,
            storage: store.backend_label(),
        });
    }
    Ok(results)
}

pub fn collect_provider_secrets(
    store: &dyn SecretStore,
) -> Result<HashMap<String, Option<String>>, KeychainError> {
    let mut map = HashMap::with_capacity(ALLOWED_PROVIDERS.len());
    for provider in ALLOWED_PROVIDERS {
        map.insert(provider.to_string(), store.get_secret(provider)?);
    }
    Ok(map)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stores_checks_and_deletes_secrets_without_exposing_unknown_providers() {
        let store = MemorySecretStore::default();
        assert!(matches!(
            store.set_secret("unknown_provider", "sk-123"),
            Err(KeychainError::UnsupportedProvider(_))
        ));
        assert!(matches!(
            store.set_secret("openai", "   "),
            Err(KeychainError::EmptySecret)
        ));

        store.set_secret("openai", "sk-test-secret").expect("set");
        let statuses = list_provider_statuses(&store).expect("statuses");
        assert!(statuses
            .iter()
            .any(|s| s.provider == "openai" && s.configured));
        assert!(statuses
            .iter()
            .any(|s| s.provider == "elevenlabs" && !s.configured));

        assert_eq!(
            store.get_secret("openai").expect("get").as_deref(),
            Some("sk-test-secret")
        );

        store.delete_secret("openai").expect("delete");
        assert_eq!(store.get_secret("openai").expect("get after del"), None);
    }
}
