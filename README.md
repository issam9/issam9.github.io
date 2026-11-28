# ML Blog

Personal ML/NLP blog built with [Quarto](https://quarto.org/) and deployed to GitHub Pages at <https://issam9.github.io/ml-blog>.

## Local Development

Install [Quarto](https://quarto.org/docs/get-started/), then run:

```bash
quarto preview
```

To build the static site into `_site/`:

```bash
quarto render
```

## Adding a New Post

Create a new folder under `posts/` (e.g. `posts/my-new-post/`) containing either:

- **Markdown / Quarto (`index.qmd`):**
  ```markdown
  ---
  title: "My Post Title"
  description: "A short summary of the post."
  date: "2026-11-22"
  categories: [NLP, LLM]
  ---

  Your content here...
  ```
- **Jupyter Notebook (`index.ipynb`):**
  Add a `raw` cell at the top of the notebook with the same YAML frontmatter (`--- ... ---`).

## Publications

Publications on `publications.qmd` are automatically fetched from [OpenAlex](https://openalex.org/authors/A5078022416) by `scripts/fetch_publications.py`:

- Run locally to refresh: `python3 scripts/fetch_publications.py`
- Use `publications_overrides.json` to exclude specific DOIs/OpenAlex IDs or attach extra links (e.g., Code, Slides, Project) to a paper.

## Deployment

Pushing to `master`—or the weekly Monday schedule—triggers `.github/workflows/publish.yml`, which refreshes publications from OpenAlex, renders the site with Quarto, and publishes it to the `gh-pages` branch.
