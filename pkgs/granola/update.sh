# Bump pkgs/granola to the release Granola's own auto-updater is serving, then
# re-pin the better-sqlite3-multiple-ciphers release binding.gyp comes from to
# whatever that release bundles. Run from the repo root (scripts/update-packages.sh
# does). Body of a writeShellApplication, so errexit/nounset/pipefail are on.

file=pkgs/granola/default.nix
bundle=Granola.app/Contents

feed="$(curl -fsSL https://api.granola.ai/v1/check-for-update/latest-mac.yml)"
version="$(yq -r .version <<<"$feed")"

# The feed lists one zip per architecture (x64, arm64, universal); its top-level
# path/sha512 is just the first of them (x64 since 7.907.0), so pick the
# universal one src.url names out of files[].
zipName="Granola-$version-mac-universal.zip"
sha512="$(zipName="$zipName" yq -r '.files[] | select(.url == strenv(zipName)) | .sha512' <<<"$feed")"
if [[ -z "$sha512" || "$sha512" == "null" ]]; then
  echo "granola: the feed no longer lists $zipName (it has: $(yq -r '[.files[].url] | join(", ")' <<<"$feed")); update src.url in $file" >&2
  exit 1
fi
hash="sha512-$sha512"

oldVersion="$(nix eval --raw .#granola.version)"
if [[ "$version" == "$oldVersion" ]]; then
  echo "granola: already at $version"
  exit 0
fi

oldHash="$(nix eval --raw .#granola.src.outputHash)"
sed -i -e "s|version = \"$oldVersion\";|version = \"$version\";|" -e "s|$oldHash|$hash|" "$file"
echo "granola: $oldVersion -> $version"

# Fetching src here also leaves it in the store for the rebuild.
zip="$(nix build --no-link --print-out-paths .#granola.src)"

sqliteVersion="$(unzip -p "$zip" \
  "$bundle/Resources/app.asar.unpacked/node_modules/better-sqlite3-multiple-ciphers/package.json" |
  jq -r .version)"
oldSqliteVersion="$(nix eval --raw .#granola.sqliteCipher.version)"
if [[ "$sqliteVersion" != "$oldSqliteVersion" ]]; then
  oldSqliteHash="$(nix eval --raw .#granola.sqliteCipher.src.outputHash)"
  sqliteHash="$(curl -fsSL "https://registry.npmjs.org/better-sqlite3-multiple-ciphers/$sqliteVersion" |
    jq -r .dist.integrity)"
  sed -i -e "s|version = \"$oldSqliteVersion\";|version = \"$sqliteVersion\";|" \
    -e "s|$oldSqliteHash|$sqliteHash|" "$file"
  echo "granola: better-sqlite3-multiple-ciphers $oldSqliteVersion -> $sqliteVersion"
fi

electronVersion="$(unzip -p "$zip" \
  "$bundle/Frameworks/Electron Framework.framework/Versions/A/Resources/Info.plist" |
  grep -A1 CFBundleVersion | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')"
electronMajor="${electronVersion%%.*}"
pinnedElectron="$(nix eval --raw .#granola.electron.version)"
if [[ "$electronMajor" != "${pinnedElectron%%.*}" ]]; then
  echo "granola: $version ships Electron $electronVersion; switch the granola entry in pkgs/default.nix to electron_$electronMajor" >&2
  exit 1
fi
