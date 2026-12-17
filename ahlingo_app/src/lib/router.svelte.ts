// A small in-memory stack router: screens are pushed with params and popped
// back. No URLs, so it behaves the same in every webview.
import type { ExerciseInfo, ExerciseType } from './api';

export type Route =
  | { name: 'welcome' }
  | { name: 'home' }
  | { name: 'topics'; exerciseType: ExerciseType | null }
  /** Practise one type in one topic, endlessly. */
  | { name: 'practice'; exerciseType: ExerciseType; topicId: number; topicName: string }
  /** Work through a fixed queue (study a topic, mixed shuffle, retry mistakes). */
  | { name: 'session'; title: string; queue: ExerciseInfo[]; icon?: string }
  | { name: 'stats' }
  | { name: 'mistakes' }
  | { name: 'chat' }
  | { name: 'settings' }
  | { name: 'about' };

class Router {
  stack = $state<Route[]>([{ name: 'welcome' }]);
  get current(): Route {
    return this.stack[this.stack.length - 1];
  }
  get canGoBack(): boolean {
    return this.stack.length > 1;
  }
  push(route: Route) {
    this.stack.push(route);
  }
  replace(route: Route) {
    this.stack[this.stack.length - 1] = route;
  }
  /** Start again from `route` with nothing to go back to. */
  reset(route: Route) {
    this.stack = [route];
  }
  back() {
    if (this.stack.length > 1) this.stack.pop();
  }
}

export const router = new Router();
