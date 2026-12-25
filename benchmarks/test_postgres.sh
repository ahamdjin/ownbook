#!/bin/sh
# Build the matching PostgreSQL release for disposable tests only.
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p data/migration-audit/pg-tools
cd data/migration-audit/pg-tools
if [ -x local/bin/pg_ctl ] && [ -x local/bin/createdb ] && [ -x local/bin/initdb ] && [ -x local/bin/postgres ]; then
    local/bin/postgres --version
    exit 0
fi
file=postgresql-16.16.tar.bz2
if [ ! -e "$file" ]; then
  curl --fail --silent --show-error --retry 2 "https://ftp.postgresql.org/pub/source/v16.16/$file" -o "$file"
fi
printf '%s  %s\n' 9d5cd8633043b75740d5d59749c6b7365e6aeb53c47098b1a5e80bb18f87881a "$file" | shasum -a 256 -c -
if [ ! -d postgresql-16.16 ]; then
    tar -xjf "$file"
fi
mkdir -p build
cd build
../postgresql-16.16/configure --prefix="$PWD/../local" --without-icu --without-readline --without-zlib --without-llvm CFLAGS="-O1" >../configure.log 2>&1
make -j6 >../make.log 2>&1
make -j6 install >../install.log 2>&1
../local/bin/postgres --version
