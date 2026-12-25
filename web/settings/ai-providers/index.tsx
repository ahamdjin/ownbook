import { Card } from "../../ui";
import {
  IconSettings,
  IconSparkles,
  IconSwitchHorizontal,
} from "twenty-ui/icon";
import { Item } from "../Item";
const providers = [
  ["OpenRouter", "openrouter", "Multiple model providers"],
  ["OpenAI", "openai", "GPT"],
  ["Anthropic", "anthropic", "Claude"],
  ["Google", "google", "Gemini"],
  ["Mistral", "mistral", "Mistral AI"],
  ["xAI", "xai", "Grok"],
];
export function Providers() {
  return (
    <>
      <p>
        Ada uses the provider you connect here. All workspaces on this instance
        share its key. Requests can send record data to the provider and incur
        charges.
      </p>
      <h2>Connect a provider</h2>
      <Card.Root className="pref-group">
        {providers.map(([name, slug, detail]) => (
          <Item
            key={slug}
            title={name}
            detail={detail}
            icon={IconSparkles}
            href={
              "/settings/admin-panel/ai/" +
              (slug === "openrouter"
                ? "new-provider?provider=openrouter"
                : "providers/" + slug)
            }
          />
        ))}
      </Card.Root>
      <p>
        For a built-in provider, choose Configure beside API Key, then Edit and
        save your key. Enable a supported model in the provider’s settings. For
        OpenRouter, select Openrouter and use{" "}
        <code>https://openrouter.ai/api/v1</code> as the base URL.
      </p>
      <h2>Workspace AI</h2>
      <Card.Root className="pref-group">
        <Item
          title="Manage providers & defaults"
          icon={IconSettings}
          detail="Review configured providers and choose default models."
          href="/settings/admin-panel#ai"
        />
        <Item
          title="Models, skills & tools"
          icon={IconSettings}
          detail="Review available models, permissions, MCP connections and usage."
          href="/settings/ai"
        />
        <Item
          title="Custom provider"
          icon={IconSwitchHorizontal}
          detail="Connect another provider through the admin panel."
          href="/settings/admin-panel/ai/new-provider"
        />
      </Card.Root>
      <p>
        Ada can work with records available in OwnBook. A model key does not
        grant access to the local accounting API.
      </p>
    </>
  );
}
