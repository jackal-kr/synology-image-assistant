# Publishing to APT

This is a maintainer procedure. The feed is unavailable until first publication.
Use a normal Ubuntu checkout with Git identity configured, authenticated gh and push access.
Keep the signing key private and backed up. Choose a strong passphrase when prompted.

```bash
sudo apt install gnupg dpkg-dev gh
gpg --quick-generate-key "JOD Image Assistant APT" ed25519 sign 2y
gpg --list-secret-keys --fingerprint "JOD Image Assistant APT"
git config --local apt.signingkey YOUR_FULL_UPPERCASE_FINGERPRINT
```

After task 3 (or for an existing release matching VERSION), run VS Code task 4 or
`bash scripts/publish-apt.sh`. Compare the displayed SHA256 against your own
trusted build before confirming. The release checksum alone cannot authenticate a compromised release.
The task publishes a flat repository to gh-pages, preserves older versions and rejects repeat versions.
It needs a dedicated branch and a standard GitHub HTTPS or SSH origin.

Once, select Settings → Pages → Deploy from a branch → gh-pages → / (root).
Wait for deployment. Publish the signing fingerprint separately through a trusted channel.
Renew the key before expiry and distribute the refreshed public key to users.

## Client setup after publication

Verify the full fingerprint independently before installing the public key.

```bash
base=https://jackal-kr.github.io/synology-image-assistant
key=$(mktemp)
curl -fsSL "$base/assistant.gpg" -o "$key" && gpg --show-keys --fingerprint "$key"
```

Only after confirming a single matching primary key, in the same terminal run

```bash
sudo install -d -m 0755 /etc/apt/keyrings
sudo install -m 0644 "$key" /etc/apt/keyrings/assistant.gpg
rm "$key"
echo "deb [signed-by=/etc/apt/keyrings/assistant.gpg] $base/ ./" | sudo tee /etc/apt/sources.list.d/assistant.list
sudo apt update && apt-cache policy synology-image-assistant
sudo apt install synology-image-assistant
```

Check the candidate source before installation. Future releases arrive through normal APT upgrades.
