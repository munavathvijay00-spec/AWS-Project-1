#!/bin/bash
set -e
npm install --no-save react react-dom esbuild
./node_modules/.bin/esbuild studio.jsx --bundle --minify --outfile=studio.js
