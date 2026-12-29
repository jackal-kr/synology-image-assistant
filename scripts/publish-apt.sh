#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
name=synology-image-assistant
repo=jackal-kr/$name
version=$(cat VERSION)
[[ $version =~ ^[0-9]+(\.[0-9]+)+$ ]] || exit 1
deb=${name}_${version}_all.deb
sums=$name-$version-SHA256SUMS.txt
fail() { echo "$*" >&2; exit 1; }
key=$(git config --local apt.signingkey) || fail 'See docs/APT.md to configure apt.signingkey'
[[ $key =~ ^[A-F0-9]{40}$ ]] || fail 'Use the full uppercase GPG fingerprint'
remote=$(git remote get-url --push origin)
case "${remote%.git}" in https://github.com/$repo|git@github.com:$repo) ;; *) fail 'Unexpected origin';; esac
export GIT_AUTHOR_NAME="$(git config user.name)" GIT_AUTHOR_EMAIL="$(git config user.email)"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export LC_ALL=C
if [[ -t 0 ]]; then export GPG_TTY="$(tty)"; fi
gh release download "v$version" --repo "$repo" -p "$deb" -p "$sums" -D "$work"
cd "$work"
digest=$(awk -v file="$deb" '$2==file {print $1}' "$sums")
[[ $digest =~ ^[a-f0-9]{64}$ ]] || fail 'Missing or ambiguous checksum'
echo "$digest  $deb" | sha256sum -c -
for field in "Package:$name" "Version:$version" Architecture:all; do
    [[ $(dpkg-deb -f "$deb" "${field%:*}") == "${field#*:}" ]] || fail "$field mismatch"
done
git init -q -b gh-pages site
cd site
git remote add origin "$remote"
if [[ -n $(git ls-remote --heads origin refs/heads/gh-pages) ]]; then
    git fetch -q --depth=1 origin gh-pages
    git reset --hard FETCH_HEAD
    [[ -f .assistant-apt ]] || fail 'Unrecognized Pages site'
    old=$(cat .assistant-apt)
    dpkg --compare-versions "$version" gt "$old" || fail "Already published $old or newer"
    [[ $(gpg --show-keys --with-colons assistant.gpg | awk -F: '$1=="fpr"{print $10; exit}') == "$key" ]] || fail 'Signing key changed'
fi
echo "$version" > .assistant-apt
touch .nojekyll
gpg --batch --yes --export-options export-minimal -o assistant.gpg --export "$key"
test -s assistant.gpg
mkdir -p pool
cp "../$deb" pool/
dpkg-scanpackages -m pool /dev/null > Packages
gzip -n -9c Packages > Packages.gz
{
    echo 'Origin: JOD'
    echo 'Label: Synology Image Assistant'
    echo "Date: $(date -Ru)"
    echo 'SHA256:'
    for f in Packages Packages.gz; do
        printf ' %s %s %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$(stat -c%s "$f")" "$f"
    done
} > Release
gpg --yes -u "$key" --digest-algo SHA256 --clearsign -o InRelease Release
gpgv --keyring "$PWD/assistant.gpg" InRelease
git add .assistant-apt .nojekyll assistant.gpg Packages Packages.gz Release InRelease "pool/$deb"
git commit -qm "Publish $name $version"
echo "Signing fingerprint $key"
read -rp "Push $deb to $repo gh-pages? [y/N] " answer
[[ $answer == y ]] || exit 0
git push origin HEAD:refs/heads/gh-pages
