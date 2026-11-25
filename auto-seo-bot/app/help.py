"""Plain-language explanations for every audit issue, written for non-SEO people.

Works without any API key.
"""

from __future__ import annotations

# code -> (what it means, why it matters, how to fix, who can fix it)
HELP: dict[str, tuple[str, str, str, str]] = {
    "fetch_failed": (
        "The bot could not open this page at all.",
        "If a bot can't open it, Google probably can't either, so the page gets no visitors from search.",
        "Open the page in your browser. If it doesn't load, ask your developer or hosting company to check the server.",
        "Developer / hosting",
    ),
    "http_error": (
        "The page shows an error (like 404 'Not Found') instead of content.",
        "Error pages waste Google's time and frustrate visitors who click your links.",
        "If the page moved, set up a redirect to the new page. If it was deleted, remove links pointing to it.",
        "Developer",
    ),
    "missing_title": (
        "The page has no title. The title is the blue clickable headline shown in Google results.",
        "Without a title Google invents one, and your page looks unprofessional in results. This is one of the most important SEO items.",
        "Add a title of 50-60 characters that says what the page is about, e.g. 'Custom Web Development in Pune | Kriyon Softworks'. Use the 'Auto-fix meta tags' button to get one written for you.",
        "You (website editor) or developer",
    ),
    "short_title": (
        "The page title is very short.",
        "A short title wastes space in Google where you could describe your service and attract clicks.",
        "Make it 50-60 characters and include what you offer and where. The 'Auto-fix meta tags' button writes one for you.",
        "You (website editor)",
    ),
    "long_title": (
        "The page title is too long.",
        "Google cuts it off with '...', so people don't see the full message.",
        "Shorten it to about 60 characters, keeping the most important words first.",
        "You (website editor)",
    ),
    "missing_description": (
        "The page has no meta description, the 2-line summary shown under the title in Google.",
        "A good description convinces people to click your result instead of a competitor's.",
        "Add a 140-160 character summary with a clear benefit and a call to action. The 'Auto-fix meta tags' button writes one for you.",
        "You (website editor)",
    ),
    "short_description": (
        "The meta description (summary shown in Google) is very short.",
        "You're not using the space to persuade people to click.",
        "Expand it to 140-160 characters: what you offer, why you, and a call to action.",
        "You (website editor)",
    ),
    "long_description": (
        "The meta description is too long.",
        "Google cuts it off, so the end of your message is lost.",
        "Trim it to about 155 characters.",
        "You (website editor)",
    ),
    "missing_h1": (
        "The page has no main heading (H1), the big headline at the top of the page.",
        "Google uses the main heading to understand the page topic. Visitors use it to know they're in the right place.",
        "Add one clear headline at the top of the page describing the topic.",
        "You (website editor) or developer",
    ),
    "multiple_h1": (
        "The page has more than one main heading (H1).",
        "It makes the main topic of the page less clear to Google.",
        "Keep one H1 for the main headline; change the others to H2 (sub-headings).",
        "Developer",
    ),
    "missing_h2": (
        "The page has no sub-headings.",
        "Sub-headings make text easier to scan and help Google understand the sections.",
        "Split the content into sections with short descriptive sub-headings (H2).",
        "You (website editor)",
    ),
    "img_missing_alt": (
        "Some images have no 'alt text', a short written description of the image.",
        "Google can't see images, it reads the alt text. It also helps blind visitors using screen readers, and helps you appear in Google Images.",
        "Add a short description to each image, e.g. 'Kriyon team in a planning meeting'. Most website editors have an 'Alt text' field on images.",
        "You (website editor)",
    ),
    "missing_canonical": (
        "The page has no 'canonical' tag, which tells Google the official address of the page.",
        "Without it, Google may treat similar URLs (with/without www, tracking codes) as duplicate pages.",
        "Ask your developer to add a canonical tag, or enable it in your SEO plugin (e.g. Yoast or Rank Math on WordPress do it automatically).",
        "Developer / SEO plugin",
    ),
    "noindex": (
        "This page tells Google 'do not show me in search results'.",
        "The page will never get Google traffic. Sometimes this is left on by mistake after building a site.",
        "If you want this page in Google, remove the 'noindex' setting (on WordPress: Settings > Reading, and your SEO plugin's page settings).",
        "Developer / website editor",
    ),
    "missing_viewport": (
        "The page isn't set up properly for mobile phones.",
        "Most searches happen on phones, and Google ranks mobile-unfriendly pages lower.",
        "Ask your developer to add the mobile 'viewport' tag and check the page looks good on a phone.",
        "Developer",
    ),
    "missing_og": (
        "The page has no social sharing tags (Open Graph).",
        "When someone shares your link on WhatsApp, LinkedIn or Facebook, it shows a plain link instead of a nice preview with image and title.",
        "Add Open Graph tags. The 'Auto-fix meta tags' button generates them; SEO plugins can add them too.",
        "Developer / SEO plugin",
    ),
    "missing_schema": (
        "The page has no structured data (schema), extra information written for Google.",
        "Structured data can give you richer Google results (company info, FAQs, star ratings) that get more clicks.",
        "The 'Auto-fix meta tags' button writes it for you; ask your developer to paste it into the page.",
        "Developer",
    ),
    "missing_lang": (
        "The page doesn't declare its language.",
        "It helps Google show the page to people searching in that language.",
        "Ask your developer to add lang=\"en\" (or your language) to the page's <html> tag.",
        "Developer",
    ),
    "thin_content": (
        "The page has very little text.",
        "Google ranks pages that fully answer a question. Pages with a few lines rarely rank.",
        "Add useful text: explain your service, who it's for, the process, prices or FAQs. Aim for 300+ words. The Content tab can write a draft.",
        "You / content writer",
    ),
    "slow_page": (
        "The page takes a long time to respond.",
        "Slow pages rank lower and many visitors leave before they load.",
        "Ask your developer to enable caching, compress images and check hosting speed.",
        "Developer / hosting",
    ),
    "heavy_page": (
        "The page's code is very large.",
        "Large pages load slowly, especially on mobile data.",
        "Ask your developer to remove unused code and plugins.",
        "Developer",
    ),
    "no_https": (
        "The site doesn't use a secure connection (HTTPS, the padlock in the browser).",
        "Google ranks secure sites higher and browsers show 'Not secure' warnings that scare visitors away.",
        "Ask your hosting company to install a free SSL certificate (Let's Encrypt) and redirect all pages to https.",
        "Hosting / developer",
    ),
    "missing_robots": (
        "The site has no robots.txt file, a small file that guides search engines.",
        "It's not critical, but it's a standard file that helps Google crawl the site properly and find your sitemap.",
        "Ask your developer to add a robots.txt that allows everything and lists your sitemap.",
        "Developer",
    ),
    "robots_blocks_all": (
        "The robots.txt file tells Google not to visit ANY page of your site.",
        "Your whole site can disappear from Google. This is often left on by mistake after development.",
        "Fix immediately: remove the 'Disallow: /' line from robots.txt (on WordPress uncheck 'Discourage search engines' in Settings > Reading).",
        "Developer - urgent",
    ),
    "missing_sitemap": (
        "The site has no sitemap, a list of all your pages for Google.",
        "A sitemap helps Google find and index all your pages faster.",
        "Create one (SEO plugins do it automatically) and submit it in Google Search Console.",
        "Developer / SEO plugin",
    ),
    "broken_link": (
        "A link on your site points to a page that doesn't work.",
        "Broken links frustrate visitors and waste Google's crawl time.",
        "Update the link to the correct page or remove it.",
        "You (website editor)",
    ),
    "utility_pages_open": (
        "Shop and account pages (cart, login, signup, wishlist) can be visited by Google.",
        "They have no useful content for searchers and waste Google's time on your site.",
        "Add 'Disallow' lines for them in robots.txt (the Autopilot does this automatically when it can "
        "edit your Odoo robots.txt).",
        "Developer / Autopilot",
    ),
    "robots_bad_sitemap": (
        "The robots.txt file points to your sitemap with a short address like '/sitemap.xml'.",
        "The rules for robots.txt require the full address, so Google may ignore the line and find new pages more slowly.",
        "In Odoo: Website > Configuration > Settings > Robots.txt > Edit, and change the line to: "
        "Sitemap: https://www.yoursite.com/sitemap.xml",
        "You (website editor)",
    ),
    "duplicate_host": (
        "Your website opens at more than one address (for example with and without 'www', or http and https).",
        "Google sees the same pages twice, splits your ranking between them, and may show the wrong address.",
        "Ask your developer or hosting company to permanently redirect (301) every other address to your main one.",
        "Developer / hosting",
    ),
    "odoo_subdomain": (
        "Odoo websites often also exist at a free <name>.odoo.com address from when they were created.",
        "If that address still shows your site, Google may pick it instead of your real domain.",
        "Open <name>.odoo.com in a private window. If it doesn't jump to your domain, ask Odoo support to redirect it (301), and set web.base.url to your domain in Odoo's System Parameters.",
        "You + Odoo support",
    ),
    "unchecked_links": (
        "The bot couldn't reach some links to other websites, so it couldn't check them.",
        "Usually they're fine: some sites (like WhatsApp or LinkedIn) block bots. But a dead link would annoy visitors.",
        "Click each listed link in your browser. If it opens, nothing to do. If not, fix or remove it.",
        "You (website editor)",
    ),
    "duplicate_title": (
        "Several pages have exactly the same title.",
        "Google can't tell which page to show, so they compete against each other.",
        "Give every page its own unique title describing that specific page.",
        "You (website editor)",
    ),
    "duplicate_description": (
        "Several pages have the same meta description.",
        "Each page should have its own summary so searchers know what's different.",
        "Write a unique description for each page.",
        "You (website editor)",
    ),
}


def explain(code: str) -> dict | None:
    item = HELP.get(code)
    if not item:
        return None
    what, why, how, who = item
    return {"what": what, "why": why, "how": how, "who": who}
