import { Outlet } from "react-router-dom";
import ThemeToggle from "../components/ThemeToggle";

function MainLayout() {
  return (
    <>
      <Outlet />
      <ThemeToggle />
    </>
  );
}

export default MainLayout;
