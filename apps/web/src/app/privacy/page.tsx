import type { Metadata } from "next";

import styles from "./privacy.module.css";

export const metadata: Metadata = {
  title: "Privacy Policy | Contexo",
  description: "How Contexo handles information in its browser extension and online knowledge workspace.",
};

export default function PrivacyPage() {
  return (
    <main className={styles.policy}>
      <p className={styles.brand}>CONTEXO</p>
      <h1>Privacy Policy</h1>
      <p>This policy describes how Contexo handles information when you use its browser extension and online knowledge workspace at <a href="https://contexo-seven.vercel.app">contexo-seven.vercel.app</a>.</p>
      <h2>Information we collect</h2>
      <ul>
      <li>Account information, such as your name, email address, authentication identifiers and session information, when you sign in.</li>
      <li>Content you choose to save or import, including webpage addresses, titles, selected text, relevant webpage excerpts, image addresses, preview metadata, uploaded files and imported documents.</li>
      <li>Workspace information, including your saved items, Spaces, organization preferences, extraction status and connected integrations.</li>
      <li>Technical and diagnostic information, such as request errors, service activity, browser and session information where needed to operate or secure the service.</li>
      </ul>
      <h2>How the extension handles browsing data</h2>
      <p>The extension runs capture helpers on supported websites to identify the active page, selected text and relevant media or page metadata. When you use a save action, the extension sends the requested content and source information to Contexo. Its local storage keeps the information needed to maintain your extension session and account state. The extension&apos;s purpose is to save content you request to your own workspace.</p>
      <h2>How we use information</h2>
      <p>We use information to authenticate you, save and organize content, provide extraction and search, maintain connections you authorize, troubleshoot problems, protect accounts and operate Contexo. Saved content may be extracted, indexed, embedded and ranked to make it searchable. Workspace access is associated with your authenticated account.</p>
      <h2>Service providers and connected applications</h2>
      <p>Contexo uses infrastructure services including Vercel, Railway and Neon to host the application, run its backend and store data. Google supports Google sign-in. Depending on the features you use, content or source URLs may be processed by extraction providers such as AnyAPI and AI model providers through OpenRouter for extraction, indexing or relevance ranking. These services receive information needed for the requested processing.</p>
      <p>If you connect Google Drive or Notion, Contexo accesses the files or resources you authorize and imports the content you select. When you authorize an MCP client such as ChatGPT or Claude, that client may receive content and source details from your accessible Spaces in response to your requests. These third-party services have their own privacy practices. You can manage or disconnect integrations in Contexo.</p>
      <h2>Data sharing and limited use</h2>
      <p>Contexo uses browser-extension data to provide its stated capture and knowledge-workspace features. Contexo does not sell that data or use it for personalized advertising. Information is shared with service providers needed to deliver the features you use, connected applications you authorize, or as required by law. Use and transfer of information received from Google APIs will comply with the <a href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>, including its Limited Use requirements, where applicable.</p>
      <h2>Retention and your choices</h2>
      <p>Saved content remains in your workspace until you delete it or request account removal, subject to operational backups, security records and applicable legal requirements. You can delete saved items in Contexo, disconnect connected services and sign out. Disconnecting an import provider does not automatically remove previously imported content. You can contact us to request access, correction or deletion of your personal information.</p>
      <h2>Security</h2>
      <p>Contexo uses authenticated access, encrypted network connections and account-scoped access controls to protect workspace information. Please keep your sign-in credentials secure and only authorize integrations you trust.</p>
      <h2>Changes and contact</h2>
      <p>We may update this policy as Contexo changes. For privacy questions, support or data requests, email <a href="mailto:aiavatar086@gmail.com">aiavatar086@gmail.com</a>.</p>
    </main>
  );
}
