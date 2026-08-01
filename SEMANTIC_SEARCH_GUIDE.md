# 🧠 Semantic Search Enabled

## ✅ What's New

I have enabled Semantic Search in your configuration! This unlocks powerful features:

1. **Natural Language Search**: Finding "person in red shirt" or "red car" in your recordings.
2. **Frigate Triggers**: The warning you saw earlier ("Semantic Search is disabled") will now be gone.
3. **Similar Object Search**: Find other objects that look like a selected one.

## ⚙️ Configuration Applied

```yaml
semantic_search:
  enabled: true
  model_size: small  # Optimized for performance
```

## ⚠️ Important Requirements

* **RAM**: At least **8GB** of SYSTEM RAM is recommended.
* **Startup Time**: Frigate might take a few minutes to download the AI models the first time it starts.
* **Indexing**: It will only index *new* events. Old events won't be searchable immediately unless you manually reindex (which uses a lot of CPU).

## 🚀 How to Use

1. Go to **Explore** -> **Events**.
2. Use the search bar to type descriptions like:
    * "delivery truck"
    * "person holding a bag"
    * "dog running"

## 🔄 Status

Frigate has been restarted. Give it a minute or two to fully initialize the new AI models.

**System Limits**: If you notice your system slowing down, you can disable this feature by removing the `semantic_search` section from `config/config.yaml`.
