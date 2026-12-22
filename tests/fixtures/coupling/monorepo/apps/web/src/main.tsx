import { Button } from "@repo/ui/button";
import { Home } from "@repo/ui/icons/home";
import { theme } from "@repo/ui";
import { format } from "@/lib/format";
import React from "react";

export const App = () => (
  <Button style={theme}>
    <Home />
    {format(1)}
  </Button>
);
