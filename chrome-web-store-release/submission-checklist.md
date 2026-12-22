# Submission checklist

- [x] Developer registration (confirmed by publisher).
- [x] Production ZIP, icon, listing copy and three 1280 × 800 screenshots prepared.
- [x] ZIP verified as Manifest V3, version 0.1.0, targeting the production Contexo URL. No environment files, source maps or development dependencies are included.
- [ ] Publisher confirms the privacy policy's data retention, service-provider use and no-sale/no-advertising statements reflect actual operations.
- [x] Publish the privacy policy at a publicly accessible HTTPS URL and test it without signing in. Verified HTTP 200 at https://contexo-seven.vercel.app/privacy on production commit `2c0bf9f`.
- [ ] Open the Chrome Web Store developer dashboard and upload the ZIP as a new item.
- [ ] Enter the listing copy, icon, screenshots, public support email and the verified privacy policy URL.
- [ ] Complete the Privacy practices form using the permission and disclosure notes.
- [ ] Add reviewer access instructions or a dedicated test account if needed.
- [ ] Select Unlisted visibility and submit for review.
- [ ] Test installation and updating from the store after approval.

For future releases, increment the manifest version, build the production extension and upload a new ZIP to the same store item. Changes to the web dashboard/API can deploy independently. Chrome updates the installed extension once the new extension version becomes available.
