# Public release checklist

This repository is prepared for GitHub Pages but has **not** been published by the implementation session.

Before making the repository or Pages site public, the authors must:

- [ ] Approve public release of every CSV, figure, workbook and PDF in `tables/` and `supplementary/`, plus the 24 condition-specific interaction-sample JSON files in `data/interaction_samples/`.
- [ ] Confirm that public release is compatible with the manuscript's review process and anonymity requirements.
- [ ] Choose the software license and add the author-approved `LICENSE` file. No license has been selected by default.
- [ ] Complete `CITATION.cff.template`, rename it to `CITATION.cff`, and verify author names, ORCID identifiers, repository URL and version DOI.
- [ ] Confirm that Table S1.1 is still intentionally marked `PENDING_AUTHOR_INPUT`, or add the approved table and update the guide.
- [ ] Review `qa/data_validation.json`, `qa/static_validation.json` and `qa/ui_validation.md`.
- [ ] Create or select the GitHub repository, push the files, then choose **GitHub Actions** as the Pages source.
- [ ] Verify the deployed project-path URL, downloads, guide and mobile layout before sharing the link.
- [ ] Create a versioned GitHub release before registering a Zenodo DOI. Never overwrite an older archived version.
- [ ] Update manuscript Data availability only after the Pages URL and DOI are actually accessible.

Google Drive is an optional backup, not the runtime host. No Zenodo or Drive operation is configured by this local delivery.
