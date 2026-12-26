import { ListItem } from "../ui";
import React from "react";
import { IconChevronRight } from "twenty-ui/icon";
import { host } from "../host";

export function Item({
  icon: Icon,
  title,
  detail,
  href,
}: {
  icon: React.ElementType;
  title: string;
  detail: string;
  href: string;
}) {
  return (
    <ListItem
      render={<a href={host + href} target="_top" />}
      startIcon={<Icon size={16} />}
      description={detail}
      descriptionPlacement="below"
      endIcon={<IconChevronRight size={14} />}
    >
      {title}
    </ListItem>
  );
}
