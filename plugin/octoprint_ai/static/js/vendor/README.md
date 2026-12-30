`three.bundle.js` holds the parts of [three.js](https://threejs.org) 0.188.0 (MIT) that `viewer.js` uses, so nobody needs a build step to work on the plugin.

To rebuild it, for a new version or when `viewer.js` needs another class, edit `three.entry.js` and run this in an empty folder that holds a copy of it:

```sh
npm install three@0.188.0 esbuild@0.25
npx esbuild three.entry.js --bundle --minify --format=esm --outfile=three.bundle.js
```
