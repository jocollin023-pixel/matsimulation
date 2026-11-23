/*
 * Workaround for a bug in dash-mp-components 0.5.2 (CrystalToolkitScene).
 *
 * With in-app navigation, leaving the Submit page unmounts the 3D scene, but the scene's
 * resize listener is not removed. When the page is opened again, that stale listener
 * calls resizeRendererToDisplaySize() on the disposed renderer and throws
 * "Cannot read properties of null (reading 'domElement')". The new scene is unaffected.
 *
 * Only this exact error from that function is silenced; every other error is reported
 * normally. Remove this file when dash-mp-components fixes the cleanup.
 */
window.addEventListener("error", function (event) {
  var err = event.error;
  if (err instanceof TypeError &&
      /reading 'domElement'/.test(err.message || "") &&
      /resizeRendererToDisplaySize/.test(err.stack || "")) {
    event.preventDefault();
  }
});
