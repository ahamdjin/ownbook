// Keep Twenty's own items, permissions, links and translated titles. Only
// regroup known Workspace destinations. Leave new or unrecognised items alone.
export function withBookSettings(sections, pages) {
  const workspace = sections.find((section) =>
    section.items.some((item) => item.path === "general" && !item.isHidden),
  );
  const groups = [
    ["Data & layout", ["objects", "layout"]],
    ["Connections", ["applications", "communications", "ai", "developers"]],
  ];
  const top = pages.filter((page) => page.top && !page.admin);
  const result = workspace && top.length ? [{ label: "Setup", items: top }] : [];
  for (const section of sections) {
    const items = section.items.flatMap((item) => {
      if (item.isHidden || !item.path) return [item];
      return [
        item,
        ...pages.filter(
          (page) => page.after === item.path && (page.admin || workspace),
        ),
      ];
    });
    if (section !== workspace) {
      result.push({ ...section, items });
      continue;
    }
    const destinations = groups.map(([label, paths]) => ({
      label,
      items: items.filter((item) => paths.includes(item.after || item.path)),
    }));
    const moved = new Set(destinations.flatMap((group) => group.items));
    result.push({...section, items: items.filter((item) => !moved.has(item))});
    const [data, connections] = destinations;
    const labels = new Set(pages.map((page) => page.section).filter(Boolean));
    result.push(...[
      data,
      ...Array.from(labels, (label) => ({
        label, items: pages.filter((page) => page.section === label),
      })),
      connections,
    ].filter((group) => group.items.some((item) => !item.isHidden)));
  }
  return result;
}
