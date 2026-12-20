import { lazy, Suspense, type ComponentProps } from "react";
import { Loading } from "./States";

// The map library is large; it is downloaded only when a map is first shown.
const TeamMapView = lazy(() => import("./TeamMap"));
const RoutePlannerView = lazy(() => import("./RoutePlanner"));
const MapPickerView = lazy(() => import("./MapPicker"));

export const TeamMap = (props: ComponentProps<typeof TeamMapView>) => (
  <Suspense fallback={<Loading />}>
    <TeamMapView {...props} />
  </Suspense>
);
export const RoutePlanner = (props: ComponentProps<typeof RoutePlannerView>) => (
  <Suspense fallback={<Loading />}>
    <RoutePlannerView {...props} />
  </Suspense>
);
export const MapPicker = (props: ComponentProps<typeof MapPickerView>) => (
  <Suspense fallback={<Loading />}>
    <MapPickerView {...props} />
  </Suspense>
);
